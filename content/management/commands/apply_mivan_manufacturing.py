"""Stage the supplied manufacturing copy and its unreviewed translations."""
import copy
import json
from pathlib import Path
from uuid import UUID, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException
from content.models import Entry, PublishedEntry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock

LOCALES = ("en", "ar", "fr", "ru")
FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "manufacturing.json"
NS = UUID("f0ed4e67-759a-4a05-acac-3cf6c2ab764e")
TECH = "manufacturing-technology"
QUALITY = "quality-certifications"


class Command(BaseCommand):
    help = "Stage manufacturing pages; dry run by default. EN/FR/RU are draft translations. Never publish without translation review."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--publish-reviewed-translations", action="store_true",
                            help="Use only after EN/FR/RU have been compared to the employer-approved text.")

    def handle(self, *args, **opts):
        self.changed = self.published = 0
        self.reviewed = opts["publish_reviewed_translations"]
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        try:
            with transaction.atomic():
                _mutation_lock()
                for path, data in fixture["pages"].items():
                    self.install(path, data)
                if not opts["apply"]:
                    transaction.set_rollback(True)
        except APIException as exc:
            raise CommandError(f"No updates committed: {exc.detail}") from exc
        self.stdout.write(self.style.SUCCESS(
            f"{'APPLIED' if opts['apply'] else 'DRY RUN (rolled back)'}: "
            f"{self.changed} changed, {self.published} published; "
            f"Quality & Certifications has no supplied certificate data. "
            f"Existing unrelated pages untouched."
        ))

    def snapshot_agrees(self, row):
        snap = PublishedEntry.objects.filter(entry=row, is_live=True).first()
        if snap and any(getattr(row, k) != getattr(snap, k) for k in (*LOCALES, "fields", "asset")):
            raise CommandError(f"Unpublished editor changes on {row.module} {row.pk}.")

    def upsert(self, module, key, title, fields, row=None):
        values = {**{l: title[l] for l in LOCALES}, "fields": fields}
        if row is None:
            row = create_entry({"module": module, **values, "asset": ""},
                               entry_id=uuid5(NS, f"{module}:{key}"))
            self.changed += 1
        elif any(getattr(row, k) != v for k, v in values.items()):
            self.snapshot_agrees(row)
            row = update_entry(row.pk, {**values, "version": row.version})
            self.changed += 1
        return row

    def publish(self, row):
        if not (row.status == "published" and PublishedEntry.objects.filter(
                entry=row, is_live=True, version=row.version).exists()):
            self.snapshot_agrees(row)
            row = publish_entry(row.pk, row.version)
            self.published += 1
        return row

    def install(self, path, data):
        if path not in (TECH, QUALITY):
            raise CommandError("Unexpected manufacturing path.")
        title=data["title"]
        page=Entry.objects.filter(module="Pages", path=path).first()
        if page is None:
            page=self.upsert("Pages", path, title, {"path":path,"heading":title,"sections":[],"indexable":False})
        # Quality is prepared as a record only; preserve existing content and state.
        if path==QUALITY:
            self.stdout.write("Quality & Certifications: left as-is; newly created pages are drafts.")
            return
        known=[]
        for i, block in enumerate(data["sections"],1):
            ident=uuid5(NS,f"Sections:{path}:{i}")
            row=Entry.objects.filter(pk=ident).first()
            field_patch={"path":path,"page":str(page.pk),"position":i,"blockType":"manufacturing",
                         "heading":block["heading"],"body":block["body"]}
            if row:
                # A reviewed/edited translation must never be overwritten by the fixture.
                if row.module!="Sections" or any(row.fields.get(k)!=v for k,v in field_patch.items()):
                    raise CommandError(f"Manufacturing section {i} has editorial changes. Preserve and review in the CMS instead.")
            else:
                row=self.upsert("Sections", f"{path}:{i}", block["heading"], field_patch)
            if self.reviewed:
                row=self.publish(row)
            known.append(str(row.pk))
        existing=page.fields.get("sections",[])
        if existing and existing!=known:
            raise CommandError("Manufacturing page already has other sections; no overwrite.")
        f=copy.deepcopy(page.fields)
        f.update(path=path,heading=title,sections=known,indexable=bool(self.reviewed or f.get("indexable")))
        if f.get("heading")!=page.fields.get("heading") and existing:
            raise CommandError("Manufacturing page heading edited; no overwrite.")
        page=self.upsert("Pages",path,title,f,page)
        if self.reviewed:
            page=self.publish(page)
        self.stdout.write(f"Manufacturing & Technology: {len(known)} sections; {'reviewed and published' if self.reviewed else 'draft translations retained'}.")
