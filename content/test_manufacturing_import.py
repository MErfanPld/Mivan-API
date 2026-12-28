from io import StringIO
from django.test import TestCase
from django.core.management import call_command, CommandError
from content.models import Entry, PublishedEntry
from content.services import update_entry

class ManufacturingImportTests(TestCase):
    def install(self, **opts):
        out=StringIO()
        call_command("apply_mivan_manufacturing",stdout=out,**opts)
        return out.getvalue()

    def test_dry_run_drafts_approved_publish_and_idempotence(self):
        call_command("import_mivan_seed",stdout=StringIO())
        originals=list(Entry.objects.order_by("id").values())
        self.install()
        self.assertEqual(list(Entry.objects.order_by("id").values()),originals)
        self.assertIn("8 changed, 0 published",self.install(apply=True))
        self.assertIn("0 changed, 0 published",self.install(apply=True))
        page=Entry.objects.get(module="Pages",path="manufacturing-technology")
        self.assertEqual(len(page.fields["sections"]),5)
        self.assertFalse(page.fields["indexable"])
        self.assertFalse(PublishedEntry.objects.exists())
        self.assertEqual(Entry.objects.get(module="Pages",path="quality-certifications").status,"draft")
        self.assertIn("6 published",self.install(apply=True,publish_reviewed_translations=True))
        snap=PublishedEntry.objects.get(module="Pages",path="manufacturing-technology",is_live=True)
        self.assertTrue(snap.fields["indexable"])
        self.assertEqual(len(snap.fields["sections"]),5)
        self.assertFalse(PublishedEntry.objects.filter(module="Pages",path="quality-certifications").exists())
        self.assertEqual(list(Entry.objects.filter(pk__in=[o["id"] for o in originals]).order_by("id").values()),originals)
        self.assertIn("0 changed, 0 published",self.install(apply=True,publish_reviewed_translations=True))
        self.assertIn("0 changed, 0 published",self.install(apply=True))

    def test_refuses_editor_changes(self):
        self.install(apply=True)
        section=Entry.objects.filter(module="Sections",path="manufacturing-technology").first()
        modified={**section.fields,"body":{**section.fields["body"],"en":"Editor reviewed translation"}}
        update_entry(section.pk,{"fields":modified,"version":section.version})
        before=list(Entry.objects.order_by("id").values())
        with self.assertRaises(CommandError):
            self.install(apply=True)
        self.assertEqual(list(Entry.objects.order_by("id").values()),before)
