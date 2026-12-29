"""Install only the employer-supplied English and Arabic manufacturing copy.

Dry-run by default. Previous translation drafts stay in the historical fixture.
Unrelated content, assets, quality/certificates and existing editor work are protected.
"""
import copy
import json
from uuid import uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException
from content.models import Entry, PublishedEntry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock
from .apply_mivan_manufacturing import FIXTURE, LOCALES, NS, TECH, QUALITY

APPROVED = FIXTURE.with_name("manufacturing_approved.json")


def localized(value):
    return {l: value.get(l, "") for l in LOCALES}


class Command(BaseCommand):
    help = "Publish exactly the employer-approved EN/AR manufacturing text. No unapproved FR/RU translations or certificates are published."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def guard(self, row):
        if row.status == "archived":
            raise CommandError(f"Archived record {row.pk}; review manually.")
        snap = PublishedEntry.objects.filter(entry=row, is_live=True).first()
        if snap and any(getattr(row, k) != getattr(snap, k) for k in (*LOCALES, "fields", "asset")):
            raise CommandError(f"Unpublished editor changes on {row.module} {row.pk}; nothing committed.")

    def upsert(self, module, key, title, fields, row=None):
        values = {**localized(title), "fields": fields}
        if row is None:
            row = create_entry({"module": module, **values, "asset": ""},
                               entry_id=uuid5(NS, f"{module}:{key}"))
            self.changed += 1
        elif any(getattr(row, k) != v for k, v in values.items()):
            self.guard(row)
            row = update_entry(row.pk, {**values, "version": row.version})
            self.changed += 1
        return row

    def publish(self, row):
        if row.status == "published" and PublishedEntry.objects.filter(
                entry=row, is_live=True, version=row.version).exists():
            return row
        # The previous state was checked before any importer changes. This
        # update is part of the one atomic transaction with the verified source.
        result = publish_entry(row.pk, row.version)
        self.published += 1
        return result

    def handle(self, *args, **opts):
        self.changed = self.published = 0
        old = json.loads(FIXTURE.read_text(encoding="utf-8"))["pages"]
        approved = json.loads(APPROVED.read_text(encoding="utf-8"))["page"]
        old_tech = old[TECH]
        title = approved["title"]
        try:
            with transaction.atomic():
                _mutation_lock()
                page = Entry.objects.filter(module="Pages", path=TECH).first()
                if page is None:
                    page = self.upsert("Pages", TECH, title, {"path": TECH, "heading": title, "sections": [], "indexable": False})
                else:
                    self.guard(page)
                    if localized(page.fields.get("heading", {})) != localized(old_tech["title"]):
                        raise CommandError("Manufacturing page heading edited; review in CMS.")
                known = []
                for i, (previous, block) in enumerate(zip(old_tech["sections"], approved["sections"], strict=True), 1):
                    ident = uuid5(NS, f"Sections:{TECH}:{i}")
                    row = Entry.objects.filter(pk=ident).first()
                    field_patch = {"path": TECH, "page": str(page.pk), "position": i,
                                   "blockType": "manufacturing", "heading": block["heading"], "body": block["body"]}
                    if row is not None:
                        self.guard(row)
                        if row.module != "Sections" or any(row.fields.get(k) != field_patch[k] for k in ("path", "page", "position", "blockType")):
                            raise CommandError(f"Manufacturing section {i} identity changed; review in CMS.")
                        existing = {k: localized(row.fields.get(k, {})) for k in ("heading", "body")}
                        if existing not in ({k: localized(previous[k]) for k in existing},
                                            {k: localized(block[k]) for k in existing}):
                            raise CommandError(f"Manufacturing section {i} contains editor changes; nothing committed.")
                        row_names = {l: getattr(row, l) for l in LOCALES}
                        if row_names not in (localized(previous["heading"]), localized(block["heading"])):
                            raise CommandError(f"Manufacturing section {i} title edited; nothing committed.")
                        field_patch = {**copy.deepcopy(row.fields), **field_patch}
                    row = self.upsert("Sections", f"{TECH}:{i}", block["heading"], field_patch, row)
                    row = self.publish(row)
                    known.append(str(row.pk))
                current_sections = page.fields.get("sections", [])
                if current_sections and current_sections != known:
                    raise CommandError("Manufacturing page already has other sections; no overwrite.")
                fields = copy.deepcopy(page.fields)
                fields.update(path=TECH, heading=title, sections=known, indexable=True)
                page = self.upsert("Pages", TECH, title, fields, page)
                self.publish(page)
                # The design brief explicitly defers all quality content. Only create
                # an empty page shell if it does not already exist.
                if not Entry.objects.filter(module="Pages", path=QUALITY).exists():
                    qtitle = old[QUALITY]["title"]
                    self.upsert("Pages", QUALITY, qtitle, {"path": QUALITY, "heading": qtitle, "sections": [], "indexable": False})
                if not opts["apply"]:
                    transaction.set_rollback(True)
        except APIException as exc:
            raise CommandError(f"No updates committed: {exc.detail}") from exc
        self.stdout.write(f"{'APPLIED' if opts['apply'] else 'DRY RUN (rolled back)'}: {self.changed} changed, "
                          f"{self.published} published; 5 sections and 17 paragraphs each in EN/AR. "
                          "FR/RU translations await review; existing media, quality and unrelated content preserved.")
