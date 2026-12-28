"""Transactional content mutations. The public API never reads mutable Entry data."""
import copy
import hashlib
import uuid
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from rest_framework.exceptions import NotFound
from .models import ContentGeneration, Entry, EntryReference, PublishedEntry
from .validation import API_MEDIA_RE, Invalid, Conflict, Validator, MEDIA_META, plain
from .locales import LOCALES, LEGACY_LOCALES, EXTRA_LOCALES, expanded_fields, preserve_omitted_translations

from .catalog import CATALOG_MODULES, validate_public_catalog

INPUT_KEYS={"module","en","ar","fr","ru","fields","asset"}
REQUIRED_INPUT_KEYS=INPUT_KEYS-set(EXTRA_LOCALES)


def project(entry):
    """Common contract projection for admin drafts and public immutable revisions."""
    published=isinstance(entry,PublishedEntry)
    return {
        "id":str(entry.entry_id if published else entry.pk),
        "module":entry.module, **{lang:getattr(entry,lang) for lang in LOCALES},
        "asset":entry.asset, "fields":expanded_fields(entry.module,entry.fields),
        "status":"published" if published else entry.status,
        "version":entry.version,
        "updatedAt":entry.updated_at.isoformat(),
    }


def _mutation_lock():
    # Content writes are modest; one DB lock serializes graph/uniqueness checks and
    # snapshots, preventing publish/unpublish races between different entries.
    ContentGeneration.objects.get_or_create(pk=1,defaults={"version":1})
    return ContentGeneration.objects.select_for_update().get(pk=1)


def public_generation():
    value=ContentGeneration.objects.filter(pk=1).values_list("version",flat=True).first()
    return value or 1


def _bump():
    ContentGeneration.objects.filter(pk=1).update(version=F("version")+1)


def _entry(pk):
    try:
        return Entry.objects.select_for_update().get(pk=pk)
    except (Entry.DoesNotExist, ValueError):
        raise NotFound("Entry not found.") from None


def _shape(data, *, creating):
    if not isinstance(data,dict):
        raise Invalid("data","Expected an object.")
    if not data:
        raise Invalid("data","At least one field is required.")
    unexpected=set(data)-INPUT_KEYS
    if unexpected:
        raise Invalid(sorted(unexpected)[0],"Unsupported or read-only property.")
    if creating:
        missing=REQUIRED_INPUT_KEYS-set(data)
        if missing:
            raise Invalid(sorted(missing)[0],"This field is required.")
    return data.copy()


def _sync_refs(entry, refs, kind):
    EntryReference.objects.filter(source=entry,kind=kind).delete()
    EntryReference.objects.bulk_create(
        [EntryReference(source=entry,target_id=pk,kind=kind,field=field[:90]) for pk,field in sorted(refs,key=lambda x:(str(x[0]),x[1]))]
    )


def _prepare(data, *, entry=None, publishing=False):
    module=data.get("module",entry.module if entry else None)
    if entry and module!=entry.module:
        raise Invalid("module","Module cannot be changed.")
    if not isinstance(module,str):
        raise Invalid("module","Expected a supported module.")
    translations={lang:plain(data.get(lang,getattr(entry,lang) if entry else "" if lang in EXTRA_LOCALES else None),lang,blank=lang in EXTRA_LOCALES) for lang in LOCALES}
    fields=data.get("fields",entry.fields if entry else None)
    if entry and "fields" in data and isinstance(fields,dict):
        fields=preserve_omitted_translations(fields,entry.fields,module)
    asset=data.get("asset",entry.asset if entry else None)
    val=Validator(module,fields,asset,publishing=publishing,entry=entry).validate()
    return module,translations,val


def _identity_available(module,val,entry=None):
    if module in ("Pages","SEO"):
        qs=Entry.objects.filter(module=module,path=val.path)
        live=PublishedEntry.objects.filter(module=module,path=val.path,is_live=True)
    elif module in ("Categories","Products","Articles","Settings",*CATALOG_MODULES):
        qs=Entry.objects.filter(module=module,slug=val.slug)
        live=PublishedEntry.objects.filter(module=module,slug=val.slug,is_live=True)
    else:
        return
    if entry:
        qs=qs.exclude(pk=entry.pk);live=live.exclude(entry=entry)
    if qs.exists() or live.exists():
        raise Conflict("An entry with this path/slug already exists.")


def _save(entry,val):
    entry.fields=val.f
    entry.asset=val.asset
    entry.path=val.path
    entry.slug=val.slug
    entry.group=val.group
    entry.save()
    _sync_refs(entry,val.refs,"draft")
    return entry


@transaction.atomic
def create_entry(data,actor=None,*,trusted_media=False,entry_id=None):
    """Create a validated draft; server-only parameters are never read from HTTP."""
    _mutation_lock()
    data=_shape(data,creating=True)
    if data["module"]=="Media" and actor is not None and not trusted_media:
        raise Invalid("module","Create media through the validated upload endpoint.")
    module,translations,val=_prepare(data)
    _identity_available(module,val)
    kwargs={"module":module,**translations}
    if entry_id is not None:
        kwargs["id"]=uuid.UUID(str(entry_id))
    return _save(Entry(**kwargs),val)


@transaction.atomic
def update_entry(pk,data,actor=None):
    _mutation_lock()
    entry=_entry(pk)
    # Optional optimistic version for backward-compatible Studio clients;
    # checked under the same row/global mutation lock.
    if isinstance(data,dict) and "version" in data:
        data=data.copy()
        _check_version(entry,data.pop("version"))
    data=_shape(data,creating=False)
    if entry.module=="Media":
        if "asset" in data and data["asset"]!=entry.asset:
            raise Invalid("asset","Uploaded asset is immutable; upload a new file.")
        if "fields" in data:
            if not isinstance(data["fields"],dict):
                raise Invalid("fields","Expected an object.")
            # Full replacement cannot change or erase authoritative upload metadata.
            for k in MEDIA_META:
                if data["fields"].get(k)!=entry.fields.get(k) or ((k in data["fields"]) != (k in entry.fields)):
                    raise Invalid("fields."+k,"Validated upload metadata is immutable.")
    module,translations,val=_prepare(data,entry=entry)
    identity_changed=(entry.path,entry.slug,entry.group)!=(val.path,val.slug,val.group)
    if identity_changed and (
        EntryReference.objects.filter(target=entry).exclude(source=entry).exists()
        or PublishedEntry.objects.filter(entry=entry,is_live=True).exists()
    ):
        raise Conflict("Path/slug/group cannot change while this entry is live or referenced.")
    _identity_available(module,val,entry)
    for lang,text in translations.items():
        setattr(entry,lang,text)
    entry.version+=1
    entry.status="draft"
    return _save(entry,val)


def _verify_media(entry,val):
    """A Media snapshot must point to a real validated upload, not a crafted path."""
    from mediafiles.models import SecureMedia
    match=API_MEDIA_RE.fullmatch(val.asset)
    if not match:
        raise Conflict("Upload and verify Media before publication.","asset")
    try:
        uploaded=SecureMedia.objects.get(pk=uuid.UUID(match.group(1)),entry_id=entry.pk)
    except SecureMedia.DoesNotExist:
        raise Conflict("Validated upload is missing.","asset") from None
    if not uploaded.validated_at or ((settings.PRODUCTION or settings.MIVAN_REQUIRE_SCAN) and not uploaded.scan_verified):
        raise Conflict("Media is awaiting validation or malware scanning.","asset")
    metadata={"storageKey":uploaded.storage_key,"mediaId":str(uploaded.pk),"mime":uploaded.mime,"bytes":uploaded.byte_size,"checksum":uploaded.checksum}
    for key,value in metadata.items():
        if val.f.get(key)!=value:
            raise Conflict("Validated media metadata does not match upload.","fields."+key)
    if hasattr(uploaded,"width") and val.f.get("width")!=uploaded.width:
        raise Conflict("Validated media dimensions do not match upload.","fields.width")
    if hasattr(uploaded,"height") and val.f.get("height")!=uploaded.height:
        raise Conflict("Validated media dimensions do not match upload.","fields.height")
    if hasattr(uploaded,"duration") and val.f.get("duration")!=uploaded.duration:
        raise Conflict("Validated media duration does not match upload.","fields.duration")
    if uploaded.mime not in {"image/jpeg","image/png","image/webp","application/pdf","video/mp4"}:
        raise Conflict("Unsupported media MIME type.","asset")
    if not all(val.f.get("alt",{}).get(l) for l in LEGACY_LOCALES):
        raise Conflict("English and Arabic alternatives are required.","fields.alt")
    from pathlib import Path
    root=Path(settings.PRIVATE_MEDIA_ROOT).resolve()
    stored=(root/uploaded.storage_key).resolve()
    try:
        if not stored.is_relative_to(root) or not stored.is_file() or stored.stat().st_size!=uploaded.byte_size:
            raise Conflict("Validated upload file is missing or changed.","asset")
        digest=hashlib.sha256()
        with stored.open("rb") as stream:
            while chunk:=stream.read(1024*1024):
                digest.update(chunk)
        if digest.hexdigest()!=uploaded.checksum:
            raise Conflict("Validated upload checksum has changed.","asset")
    except OSError:
        raise Conflict("Validated upload is inaccessible.","asset") from None
    # Derivatives must be independently verified and published before disclosure.
    deriv=val.f.get("derivatives",[])
    for url in (deriv.values() if isinstance(deriv,dict) else deriv):
        if url==val.asset:
            continue
        if not PublishedEntry.objects.filter(module="Media",is_live=True,asset=url).exists():
            raise Conflict("Publish validated media derivatives first.","fields.derivatives")
    return uploaded


def _structural_section_owner(val, field, pk=None):
    return val.module=="Sections" and (field in {"fields.page","fields.path"} or (field in {"fields.link","fields.ctaPath"} and str(pk)==val.f.get("page")))

def _private_catalog_document_ref(val, field):
    return val.module=="CatalogDocuments" and val.f.get("access")!="public" and field=="fields.document"


def _published_dependencies(val):
    ids={pk for pk,field in val.refs if not _structural_section_owner(val,field,pk) and not _private_catalog_document_ref(val,field)}
    snaps={item.entry_id:item for item in PublishedEntry.objects.filter(entry_id__in=ids,is_live=True)}
    for pk,field in val.refs:
        if _structural_section_owner(val,field,pk) or _private_catalog_document_ref(val,field):
            continue
        if pk not in snaps:
            raise Conflict("Publish referenced entries before this entry.",field)
    return snaps


def _published_requirements(entry,val,snaps):
    f=val.f
    module=entry.module

    def missing(field,msg="Complete and verify this field before publication."):
        raise Conflict(msg,"fields."+field)
    if module in CATALOG_MODULES:
        validate_public_catalog(val,snaps)
        if module=="CatalogDocuments":
            if f.get("access")!="public":
                private=Entry.objects.get(pk=f["document"],module="Media")
                if PublishedEntry.objects.filter(entry=private,is_live=True).exists():
                    missing("document","Private document cannot be public media.")
                _verify_media(private,Validator("Media",private.fields,private.asset,publishing=True,entry=private).validate())
            else:
                snap=next((x for x in snaps.values() if str(x.entry_id)==f.get("document")),None)
                if not snap or snap.fields.get("mime")!="application/pdf":missing("document","Verified PDF required.")
    if module=="Media":
        # Never publish an asset explicitly assigned to a confidential catalog document.
        if Entry.objects.filter(module="CatalogDocuments",fields__document=str(entry.pk),fields__access__in=["restricted","hidden"]).exists() or PublishedEntry.objects.filter(module="CatalogDocuments",is_live=True,fields__document=str(entry.pk),fields__access__in=["restricted","hidden"]).exists():
            missing("asset","Restricted catalog media cannot be public.")
        _verify_media(entry,val)
    if module=="Products":
        for k in ("n","sub","desc","pack","color"):
            if not f.get(k):missing(k)
    if module=="Articles":
        if not f.get("publicationDate") and not f.get("publishedAt"):missing("publicationDate")
        for l in ("en","ar"):
            if not all(f.get(l,{}).get(k) for k in ("topic","title","intro","sections")):missing(l)
    if module=="Sections":
        if not f.get("type") and not f.get("blockType"):missing("blockType")
        if "position" not in f:missing("position")
    if module=="Videos":
        if not entry.asset and not f.get("desktop"):missing("desktop")
        if "position" not in f:missing("position")
        if not f.get("en") and not (f.get("heading") and f.get("cta")):missing("heading")
        if not any(k in f for k in ("destination","id","page","link")):missing("destination")
    if module=="SEO":
        if not all(f.get("description",{}).get(l) for l in ("en","ar")):missing("description")
    if module in ("Certificates","Catalogs"):
        if not f.get("approved"):missing("approved","Document must be explicitly approved.")
        if f.get("language") not in LOCALES:missing("language")
        pdf_ids={pk for pk,field in val.refs if field in {"fields.pdf","asset"}}
        if not pdf_ids or not all(snaps[p].module=="Media" and snaps[p].fields.get("mime")=="application/pdf" for p in pdf_ids):
            missing("pdf","Publish a verified PDF first.")
        if module=="Certificates" and not f.get("issuer"):missing("issuer")
    if module=="Menus":
        # The draft graph was checked by the validator; the live graph can differ.
        p=f.get("parent")
        seen={entry.pk}
        while p:
            pid=uuid.UUID(p)
            if pid in seen:missing("parent","Published menu would contain a cycle.")
            seen.add(pid)
            parent=PublishedEntry.objects.filter(entry_id=pid,module="Menus",is_live=True).first()
            if not parent:missing("parent","Publish parent menu first.")
            if parent.fields.get("location")!=f.get("location"):
                missing("parent","Published parent menu must use the same location.")
            p=parent.fields.get("parent")
    # Verify MIME expectations of published file references.
    required_types={}
    if module=="Videos":
        required_types={"asset":"video/mp4","fields.desktop":"video/mp4","fields.mobile":"video/mp4","fields.poster":"image/","fields.mobilePoster":"image/"}
    elif module in ("Banners","Sliders","Products","Categories","Articles","SEO"):
        required_types={"fields.socialImage":"image/","fields.image":"image/"}
        if module in ("Banners","Sliders","Articles","Products","Categories"):
            required_types["asset"]="image/"
    for pk,field in val.refs:
        if _structural_section_owner(val,field,pk) or _private_catalog_document_ref(val,field):
            continue
        expected=required_types.get(field)
        if expected and snaps[pk].module=="Media" and not str(snaps[pk].fields.get("mime","")).startswith(expected):
            raise Conflict("Published media type does not match this field.",field)


def _public_fields(module,fields):
    result=copy.deepcopy(fields)
    if module=="Media":
        # Don't leak storage layout, internal checksum or provenance to public clients.
        result={k:v for k,v in result.items() if k in {"mime","bytes","width","height","duration","alt","derivatives","credit"}}
    return result


def _check_version(entry,version):
    if isinstance(version,bool) or not isinstance(version,int) or version<1:
        raise Invalid("version","Expected a positive integer version.")
    if entry.version!=version:
        raise Conflict("Entry changed; refresh its version and try again.","version")


@transaction.atomic
def publish_entry(pk,version,actor=None):
    _mutation_lock()
    entry=_entry(pk)
    _check_version(entry,version)
    if entry.status=="archived":raise Conflict("Restore archived content to a draft before publishing.")
    _,_,val=_prepare({},entry=entry,publishing=True)
    _identity_available(entry.module,val,entry)
    snaps=_published_dependencies(val)
    _published_requirements(entry,val,snaps)
    entry.version+=1
    entry.status="published"
    _save(entry,val)
    PublishedEntry.objects.filter(entry=entry,is_live=True).update(is_live=False)
    PublishedEntry.objects.create(
        entry=entry,module=entry.module,**{lang:getattr(entry,lang) for lang in LOCALES},
        fields=_public_fields(entry.module,val.f),asset=val.asset,path=val.path,slug=val.slug,
        group=val.group,version=entry.version,is_live=True,
    )
    _sync_refs(entry,{(pk,field) for pk,field in val.refs if not _structural_section_owner(val,field,pk)},"published")
    _bump()
    return entry


@transaction.atomic
def unpublish_entry(pk,version,actor=None):
    _mutation_lock()
    entry=_entry(pk)
    _check_version(entry,version)
    if EntryReference.objects.filter(target=entry,kind="published").exclude(source=entry).exists():
        raise Conflict("Unpublish dependent live entries first.")
    PublishedEntry.objects.filter(entry=entry,is_live=True).update(is_live=False)
    EntryReference.objects.filter(source=entry,kind="published").delete()
    entry.version+=1
    entry.status="draft"
    entry.save(update_fields=["version","status","updated_at"])
    _bump()
    return entry


@transaction.atomic
def delete_entry(pk,actor=None):
    _mutation_lock()
    entry=_entry(pk)
    if PublishedEntry.objects.filter(entry=entry,is_live=True).exists():
        raise Conflict("Unpublish this entry before deleting it.")
    if EntryReference.objects.filter(target=entry).exclude(source=entry).exists():
        raise Conflict("Entry is still referenced by another draft or live entry.")
    EntryReference.objects.filter(source=entry).delete()
    entry.delete()
