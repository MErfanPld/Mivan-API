"""Regression tests for the draft-only frontend handoff importer."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from content.models import Entry, PublishedEntry
from content.services import update_entry
from content.management.commands.import_mivan_seed import (
    DEFAULT_FIXTURE, entry_id, read_fixture,
)


class SeedImportTests(TestCase):
    def run_import(self, **kw):
        stream = io.StringIO()
        call_command("import_mivan_seed", stdout=stream, **kw)
        return stream.getvalue()

    def test_seed_draft_links_and_idempotence(self):
        items = read_fixture(DEFAULT_FIXTURE)
        count = len(items)
        self.assertIn(f"Imported {count} drafts", self.run_import())
        self.assertEqual(Entry.objects.count(), count)
        self.assertEqual(Entry.objects.filter(module="Pages").count(), 28)
        self.assertEqual(Entry.objects.filter(module="SEO").count(), 28)
        self.assertEqual(Entry.objects.filter(module="Products").count(), 5)
        self.assertEqual(Entry.objects.filter(module="Articles").count(), 3)
        self.assertFalse(Entry.objects.exclude(status="draft").exists())
        self.assertFalse(PublishedEntry.objects.exists())

        # Dependencies are real stable UUID references, not unvalidated source aliases.
        product = Entry.objects.get(pk=entry_id("Products:limona"))
        self.assertEqual(str(product.fields["group"]), str(entry_id("Categories:sparkling")))
        specification = Entry.objects.get(pk=entry_id("Specifications:limona"))
        self.assertEqual(str(specification.fields["product"]), str(product.pk))
        self.assertIsNone(specification.fields["nutrition"])
        self.assertIsNone(specification.fields["ingredients"])

        home = Entry.objects.get(pk=entry_id("Pages:"))
        self.assertEqual(
            [str(pk) for pk in home.fields["sections"]],
            [str(entry_id(f"Sections::{index}")) for index in (1, 2, 3)],
        )

        edited = update_entry(product.pk, {"en": "Limona (reviewed)"}, actor=None)
        before = edited.version
        self.assertIn(f"{count} existing entries unchanged", self.run_import())
        product.refresh_from_db()
        self.assertEqual(product.en, "Limona (reviewed)")
        self.assertEqual(product.version, before)
        self.assertEqual(Entry.objects.count(), count)
        self.assertFalse(PublishedEntry.objects.exists())

    def test_dry_run_and_atomic_failure(self):
        self.assertIn("Dry-run OK", self.run_import(dry_run=True))
        self.assertFalse(Entry.objects.exists())
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad-seed.json"
            original = json.loads(DEFAULT_FIXTURE.read_text(encoding="utf-8"))
            # A late invalid category reference must roll back earlier valid rows.
            next(x for x in original["entries"] if x["module"] == "Products")["fields"]["group"] = "missing-group"
            path.write_text(json.dumps(original), encoding="utf-8")
            with self.assertRaises(CommandError):
                self.run_import(fixture=path)
            self.assertFalse(Entry.objects.exists())
