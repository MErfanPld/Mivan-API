"""Import approved existing frontend content as drafts, never as live content."""

import copy
import hashlib
import json
import re
import tempfile
from pathlib import Path
from uuid import UUID, uuid5

from django.conf import settings
from django.core.files import File
from django.core.files.uploadedfile import UploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import APIException, ValidationError as APIValidationError

from content.models import Entry, PublishedEntry
from content.services import create_entry, update_entry, publish_entry
from content.validation import Conflict

# Fixed namespace: imported source keys keep stable IDs across environments/times.
SEED_NAMESPACE = UUID("44918771-1566-4f2d-8883-415c4b054f66")
DEFAULT_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "mivan-seed.json"
LOCALES = ("en", "ar", "fr", "ru")
EDITORIAL_MODULES = frozenset({
    "Pages", "Categories", "Products", "Flavors", "Packaging", "Specifications",
    "Sections", "Articles", "Videos", "Menus", "Settings", "Factory", "Production",
    "SEO", "Banners", "Sliders",
})


def entry_id(key):
    return uuid5(SEED_NAMESPACE, key)


def read_fixture(path, *, include_manifest=False):
    try:
        # Keep accidental binary dumps and unreasonably large fixtures out of this importer.
        if path.stat().st_size > 5 * 1024 * 1024:
            raise CommandError("Fixture exceeds 5 MiB.")
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CommandError(f"Unable to read seed fixture: {exc}") from exc
    if not isinstance(document, dict) or document.get("format") not in (1, 2):
        raise CommandError("Unsupported seed fixture format.")
    if not isinstance(document.get("entries"), list):
        raise CommandError("Fixture entries must be an array.")
    seen = set()
    for item in document["entries"]:
        if not isinstance(item, dict):
            raise CommandError("Fixture entry must be an object.")
        expected = {"key", "module", "en", "ar", "fields", "asset"}
        allowed = expected | {"fr", "ru"}
        if not expected <= set(item) <= allowed or (document["format"] == 2 and set(item) != allowed):
            raise CommandError("Unexpected seed entry fields; only content drafts are allowed.")
        module, key = item["module"], item["key"]
        if not isinstance(module, str) or module not in EDITORIAL_MODULES or not isinstance(key, str) or not key.startswith(module + ":"):
            raise CommandError("Invalid editorial seed module or key.")
        if len(key) > 400 or key in seen:
            raise CommandError("Duplicate or too-long source key.")
        seen.add(key)
        if not isinstance(item["fields"], dict) or not isinstance(item["asset"], str):
            raise CommandError(f"Invalid fields or asset in {key}.")
        if any(not isinstance(item[l], str) or not item[l].strip() for l in ("en", "ar")):
            raise CommandError(f"Missing bilingual labels in {key}.")
        if any(l in item and (not isinstance(item[l], str) or (document["format"] == 2 and not item[l].strip())) for l in ("fr", "ru")):
            raise CommandError(f"Invalid French or Russian labels in {key}.")
        if module == "Pages" and item["fields"].get("sections", []) != []:
            raise CommandError("Page section IDs are resolved by the importer.")
    return (document["entries"],document.get("sourceAssets",[])) if include_manifest else document["entries"]

def existing_entry(item, ident):
    """Reuse stable IDs or a uniquely identifiable existing editorial record."""
    module, fields = item["module"], item["fields"]
    qs = Entry.objects.filter(module=module).select_for_update()
    stable = Entry.objects.filter(pk=ident).select_for_update().first()
    if stable:
        if stable.module != module:
            raise CommandError(f"Existing seed id has a different module: {item['key']}.")
        return stable
    if module in {"Pages", "SEO"}:
        return qs.filter(path=fields["path"]).first()
    if module in {"Categories", "Products", "Articles"}:
        return qs.filter(slug=fields["slug"]).first()
    if module == "Settings":
        return qs.filter(slug="site").first()
    if module in {"Sections", "Banners", "Sliders"}:
        candidates = [r for r in qs.filter(path=fields["path"]) if r.fields.get("position") == fields.get("position")]
    elif module == "Menus":
        candidates = [r for r in qs if r.fields.get("location") == fields.get("location") and not r.fields.get("parent")]
    elif module == "Videos":
        candidates = [r for r in qs if r.fields.get("art") == fields.get("art")]
    elif module in {"Factory", "Production"}:
        candidates = list(qs.filter(path=fields["path"]))
    elif module in {"Flavors", "Packaging", "Specifications"}:
        product = Entry.objects.get(module="Products", slug=fields["product"])
        candidates = [r for r in qs if r.fields.get("product") == str(product.pk)]
    else:
        candidates = []
    # Existing custom rows are never overwritten, even if a different ID is in the DB.
    # For multi-row modules a single matching row is reused; ambiguous rows are not
    # treated as the same seed automatically.
    if len(candidates) > 1:
        raise CommandError(f"Ambiguous existing content for {item['key']}; review before importing.")
    return candidates[0] if candidates else None


def fill_missing(current, source):
    """Only add missing locale leaves, never replace an existing value."""
    if current is None or current == "" or current == {} or current == []:
        return copy.deepcopy(source)
    if isinstance(current,dict) and isinstance(source,dict):
        result=copy.deepcopy(current)
        for key,val in source.items():
            result[key]=fill_missing(result.get(key),val)
        return result
    return current


def fill_translation_tree(current, source):
    if not isinstance(current,dict) or not isinstance(source,dict):
        return current
    result=copy.deepcopy(current)
    # Backfill only where the source English and Arabic content is unchanged;
    # never apply a translation to an editor's revised copy.
    if "en" in current and "ar" in current and current.get("en")==source.get("en") and current.get("ar")==source.get("ar"):
        for l in ("fr","ru"):
            if l in source:
                result[l]=fill_missing(result.get(l),source[l])
    for key in current.keys() & source.keys() - set(LOCALES):
        if isinstance(current[key],dict):
            result[key]=fill_translation_tree(current[key],source[key])
        elif isinstance(current[key],list) and isinstance(source[key],list) and len(current[key])==len(source[key]):
            result[key]=[fill_translation_tree(a,b) for a,b in zip(current[key],source[key])]
    return result


def backfill_translation(entry, item):
    if entry.status != "draft" or PublishedEntry.objects.filter(entry=entry).exists():
        return False
    if entry.en != item["en"] or entry.ar != item["ar"]:
        return False
    changes = {l:item[l] for l in ("fr","ru") if item.get(l) and not getattr(entry,l,"").strip()}
    fields = fill_translation_tree(entry.fields,item["fields"])
    if fields != entry.fields:
        changes["fields"]=fields
    if changes:
        update_entry(entry.pk,changes,actor=None)
        return True
    return False

def media_seed(manifest, root, saved_files):
    """Use exactly the upload endpoint's verifier and protected storage, never a static bypass."""
    from mediafiles.models import SecureMedia
    from mediafiles.storage import private_storage
    from mediafiles.validation import FORMATS, verify_upload
    root=Path(root).resolve(strict=True)
    if not root.is_dir():
        raise CommandError("--asset-root must be the frontend public/media directory.")
    if not isinstance(manifest,list) or not manifest:
        raise CommandError("A format-2, checksummed source asset manifest is required.")
    storage=private_storage()
    mappings={}
    created=[]
    for item in manifest:
        if not isinstance(item,dict) or set(item)!={"path","bytes","sha256",*LOCALES}:
            raise CommandError("Invalid source asset manifest entry.")
        path=item["path"]
        if not isinstance(path,str) or not re.fullmatch(r"/media/[A-Za-z0-9][A-Za-z0-9._-]*",path) or path in mappings:
            raise CommandError("Invalid or duplicate source asset path.")
        digest=item["sha256"]
        if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise CommandError(f"Invalid source checksum for {path}.")
        file=root/path.split("/")[-1]
        if file.is_symlink() or not file.is_file() or file.resolve().parent!=root:
            raise CommandError(f"Missing or unsafe source asset: {path}.")
        ext=file.suffix.lower()
        if ext not in FORMATS or ext==".pdf":
            raise CommandError(f"Only original approved raster/video assets are seedable: {path}.")
        mime,_,limit,_=FORMATS[ext]
        size=file.stat().st_size
        if not 0<size<=limit or type(item["bytes"]) is not int or size!=item["bytes"]:
            raise CommandError(f"Source asset size mismatch: {path}.")
        ident=entry_id("Media:"+path+":"+digest)
        source=f"frontend seed {path} sha256:{digest}"
        asset=f"/api/v1/media/{ident}/"
        with file.open("rb") as handle:
            if hashlib.file_digest(handle,"sha256").hexdigest()!=digest:
                raise CommandError(f"Source asset checksum mismatch: {path}.")
            handle.seek(0)
            old=Entry.objects.filter(pk=ident).select_for_update().first()
            if old:
                media=SecureMedia.objects.filter(pk=ident,entry=old).first()
                if not media or old.module!="Media" or old.asset!=asset or old.fields.get("source")!=source:
                    raise CommandError(f"Existing media ID has different provenance: {path}.")
                if not storage.exists(media.storage_key):
                    raise CommandError(f"Existing validated media file missing: {path}.")
                with storage.open(media.storage_key,"rb") as stored:
                    if hashlib.file_digest(stored,"sha256").hexdigest()!=media.checksum:
                        raise CommandError(f"Existing validated media checksum mismatch: {path}.")
            else:
                with tempfile.TemporaryDirectory(prefix="mivan-seed-") as temp:
                    upload=UploadedFile(file=handle,name=file.name,content_type=mime,size=size)
                    verified=verify_upload(upload,temp)
                    key="uploads/"+ident.hex+verified.ext
                    # Never replace an unrelated file; transaction cleanup tracks newly saved files only.
                    if storage.exists(key):
                        raise CommandError(f"Unexpected preexisting storage key for {path}.")
                    with verified.path.open("rb") as clean:
                        saved=storage.save(key,File(clean))
                    saved_files.append((storage,saved))
                    if saved!=key:
                        raise CommandError(f"Storage did not preserve verified key for {path}.")
                    fields={
                        "mediaId":str(ident),"storageKey":key,"mime":verified.mime,"bytes":verified.bytes,
                        "alt":{l:item[l] for l in LOCALES},"derivatives":[],"verified":True,
                        "checksum":verified.checksum,"source":source,
                    }
                    if verified.width is not None:
                        fields.update(width=verified.width,height=verified.height)
                    if verified.duration is not None:
                        fields["duration"]=verified.duration
                    entry=create_entry({"module":"Media",**{l:item[l] for l in LOCALES},"asset":asset,"fields":fields},actor=None, trusted_media=True,entry_id=ident)
                    SecureMedia.objects.create(id=ident,entry=entry,storage_key=key,mime=verified.mime,
                        byte_size=verified.bytes,checksum=verified.checksum,scan_verified=verified.scanned,width=verified.width,
                        height=verified.height,duration=verified.duration)
                    created.append(entry.pk)
        mappings[path]=asset
    return mappings,created


def rewrite_assets(v,mapping):
    if isinstance(v,str):
        return mapping.get(v,v)
    if isinstance(v,list):
        return [rewrite_assets(item,mapping) for item in v]
    if isinstance(v,dict):
        return {key:rewrite_assets(item,mapping) for key,item in v.items()}
    return v


def publish_new_baseline(ids):
    """Only explicit newly imported, previously visible editorial content; never overwrite existing."""
    pending={}
    held=[]
    legal={"privacy","terms","cookies"}
    for e in Entry.objects.filter(pk__in=ids):
        if e.module in {"Specifications","Certificates","Catalogs"} or e.path in legal or e.path=="trade/thank-you":
            held.append((e.pk,"client content approval required"))
        elif e.module=="Articles" and not (e.fields.get("publicationDate") or e.fields.get("publishedAt")):
            held.append((e.pk,"article publication date unconfirmed"))
        elif e.module=="SEO" and not all(e.fields.get("description",{}).get(l) for l in LOCALES):
            held.append((e.pk,"source SEO description unavailable"))
        else:
            pending[e.pk]=e
    published=0
    # The validated public graph enforces ordering. Only dependency conflicts may defer;
    # all other validation failures abort the atomic import, avoiding partial bad publication.
    while pending:
        progress=False
        for pk,e in list(pending.items()):
            try:
                publish_entry(pk,e.version,actor=None)
            except Conflict as exc:
                if str(exc.detail.get("detail",""))=="Publish referenced entries before this entry.":
                    continue
                raise
            del pending[pk]
            published+=1
            progress=True
        if not progress:
            break
    held.extend((pk,"depends on an unpublished/held record") for pk in pending)
    return published,held


class Command(BaseCommand):
    help = (
        "Import the existing frontend seed into stable UUID drafts. Repeated runs "
        "skip existing records and never overwrite editor changes. Publication requires explicit approved baseline mode."
    )

    def add_arguments(self, parser):
        parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
        parser.add_argument("--dry-run", action="store_true", help="Validate and roll back all writes.")
        parser.add_argument("--fill-missing-translations", action="store_true",
            help="Explicit editorial approval to fill missing FR/RU fields of matching stable NEVER-published drafts only; preserve all existing values.")
        parser.add_argument("--asset-root", type=Path, help="Explicitly validate the original frontend public/media directory and create verified private Media drafts.")
        parser.add_argument("--publish-baseline", action="store_true", help="Explicit approval to publish newly imported complete existing baseline records using verified media only; unapproved/incomplete records remain drafts.")

    def handle(self, *args, **options):
        entries,manifest = read_fixture(Path(options["fixture"]),include_manifest=True)
        if options["publish_baseline"] and not options["asset_root"]:
            raise CommandError("--publish-baseline requires --asset-root; static asset bypass is not permitted.")
        if options["asset_root"] and getattr(settings,"QA_MODE",False):
            raise CommandError("Verified uploads require persistent storage outside synthetic QA.")
        saved_files=[]
        media_created=[]
        new_ids=[]
        published=0
        held=[]
        created = 0
        skipped = 0
        filled = 0
        item_key = ""
        # Pass one creates content records in dependency order. Pass two connects
        # new pages to ordered sections without altering records that already exist.
        new_pages = {}
        section_lists = {}
        try:
            with transaction.atomic():
                # Acquire the same graph lock used by all content mutation services.
                from content.services import _mutation_lock
                _mutation_lock()
                mapping={}
                if options["asset_root"]:
                    mapping,media_created=media_seed(manifest,options["asset_root"],saved_files)
                    new_ids.extend(media_created)
                for item in entries:
                    item_key = item["key"]
                    ident = entry_id(item_key)
                    old = existing_entry(item, ident)
                    if item["module"] == "Sections":
                        path = item["fields"]["path"]
                        position = item["fields"]["position"]
                        section_lists.setdefault(path, []).append((position, str(old.pk if old else ident)))
                    if old is not None:
                        if options["fill_missing_translations"] and old.pk == ident and backfill_translation(old,item):
                            filled += 1
                        skipped += 1
                        continue
                    data = {field: item[field] for field in ("module", "en", "ar", "fr", "ru", "fields", "asset") if field in item}
                    if mapping:
                        data=rewrite_assets(data,mapping)
                    obj = create_entry(data, actor=None, entry_id=ident)
                    new_ids.append(obj.pk)
                    if item["module"] == "Pages":
                        new_pages[item["fields"]["path"]] = obj
                    created += 1

                for path, obj in new_pages.items():
                    refs = [pk for _, pk in sorted(section_lists.get(path, []))]
                    if refs:
                        item_key = f"Pages:{path}:sections"
                        update_entry(obj.pk, {"fields": {**obj.fields, "path": path, "sections": refs}}, actor=None)

                if options["publish_baseline"]:
                    published,held=publish_new_baseline(new_ids)
                if options["dry_run"]:
                    transaction.set_rollback(True)
        except (DjangoValidationError, APIValidationError, APIException, IntegrityError, TypeError, KeyError) as exc:
            detail = getattr(exc, "detail", None) or getattr(exc, "messages", None) or str(exc)
            for storage,key in reversed(saved_files):
                storage.delete(key)
            raise CommandError(f"Seed import aborted at {item_key}: {detail}") from exc
        except BaseException:
            for storage,key in reversed(saved_files):
                storage.delete(key)
            raise
        if options["dry_run"]:
            for storage,key in reversed(saved_files):
                storage.delete(key)
        if options["asset_root"]:
            self.stdout.write(f"Verified media: {len(media_created)} new records; existing records unchanged.")
        if options["publish_baseline"]:
            self.stdout.write(f"Baseline {'would publish' if options['dry_run'] else 'published'}: {published}. Held drafts: {len(held)}.")
            for pk,reason in held:
                self.stdout.write(f"Held {pk}: {reason}")

        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(
                f"Dry-run OK: {created} would be created, {skipped} existing, {filled} translation-only backfills. No writes committed."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Imported {created} drafts; {skipped-filled} existing entries unchanged." + (f" {filled} explicit translation-only backfills." if filled else "") + " No content published." if not options["publish_baseline"] else f"Imported {created} editorial records; {skipped} existing entries skipped; {published} validated new records published."
            ))
