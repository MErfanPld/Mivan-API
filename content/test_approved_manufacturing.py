from io import StringIO
import json

from django.core.management import call_command, CommandError
from django.test import TestCase

from content.models import Entry, PublishedEntry
from content.services import update_entry
from content.management.commands.publish_mivan_approved_manufacturing import APPROVED
from content.management.commands.apply_mivan_manufacturing import TECH, QUALITY


class ApprovedManufacturingTests(TestCase):
    def command(self, **args):
        buf = StringIO()
        call_command("publish_mivan_approved_manufacturing",stdout=buf,**args)
        return buf.getvalue()

    def check_live(self):
        page=PublishedEntry.objects.get(module="Pages",path=TECH,is_live=True)
        sections=[PublishedEntry.objects.get(entry_id=id,is_live=True) for id in page.fields["sections"]]
        fixture=json.loads(APPROVED.read_text())["page"]
        for section, expected in zip(sections,fixture["sections"],strict=True):
            self.assertEqual(section.fields["heading"],expected["heading"])
            self.assertEqual(section.fields["body"],expected["body"])
            self.assertEqual(section.fields["body"]["fr"],"")
            self.assertEqual(section.fields["body"]["ru"],"")
        self.assertEqual(len(sections),5)
        for lang in ("en","ar"):
            self.assertEqual(sum(len(s.fields["body"][lang].split("\n\n")) for s in sections),17)
        self.assertEqual(sections[-1].fields["body"]["en"].split("\n\n")[-1],"Proudly Made in Oman.")
        self.assertFalse(PublishedEntry.objects.filter(module="Pages",path=QUALITY,is_live=True).exists())

    def test_existing_drafts_upgrade_exactly_and_preserve_unrelated_records(self):
        call_command("import_mivan_seed")
        call_command("apply_mivan_manufacturing",apply=True)
        before=list(Entry.objects.order_by("pk").values())
        self.assertIn("DRY RUN",self.command())
        self.assertEqual(list(Entry.objects.order_by("pk").values()),before)
        untouched=list(Entry.objects.exclude(path=TECH).order_by("pk").values())
        self.assertIn("6 published",self.command(apply=True))
        self.check_live()
        self.assertEqual(list(Entry.objects.exclude(path=TECH).order_by("pk").values()),untouched)
        self.assertIn("0 changed, 0 published",self.command(apply=True))

    def test_fresh_database(self):
        self.command(apply=True)
        self.check_live()
        self.assertEqual(Entry.objects.get(module="Pages",path=QUALITY).status,"draft")

    def test_abort_if_unreviewed_content_changed(self):
        call_command("apply_mivan_manufacturing",apply=True)
        section=Entry.objects.filter(module="Sections",path=TECH).first()
        update_entry(section.pk,{"version":section.version,"fields":{**section.fields,"body":{**section.fields["body"],"ar":"تعديل المحرر"}}})
        old=list(Entry.objects.order_by("pk").values())
        with self.assertRaises(CommandError):
            self.command(apply=True)
        self.assertEqual(old,list(Entry.objects.order_by("pk").values()))
