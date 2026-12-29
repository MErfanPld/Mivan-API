from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from content.management.commands.apply_mivan_final_navigation import MENUS
from content.models import Entry, PublishedEntry
from content.services import update_entry
from content import test_final_navigation
from editorial.models import EditorialSettings


class ClientNavigationTests(TestCase):
    def setUp(self):
        # Reproduce the previously deployed five-link arrangement.
        test_final_navigation.FinalNavImportTests.fixture(self)
        call_command("apply_mivan_final_navigation", apply=True)
        call_command("apply_mivan_menu_order", apply=True)
        self.settings = EditorialSettings.objects.get_or_create(pk=1)[0]

    create = test_final_navigation.FinalNavImportTests.create
    pub = test_final_navigation.FinalNavImportTests.pub

    def snapshot(self):
        return list(Entry.objects.exclude(module="Menus").order_by("pk").values())

    def menus(self):
        return list(Entry.objects.filter(module="Menus").order_by("pk").values())

    def test_final_order_dry_run_atomic_and_idempotent(self):
        before, previous = self.snapshot(), self.menus()
        live_before = list(PublishedEntry.objects.exclude(module="Menus").order_by("pk").values())
        result = StringIO()
        call_command("apply_mivan_client_navigation", stdout=result)
        self.assertIn("DRY RUN", result.getvalue())
        self.assertEqual(self.menus(), previous)
        call_command("apply_mivan_client_navigation", apply=True, stdout=result)
        for name, location, links in MENUS:
            row = Entry.objects.get(module="Menus", en=name)
            self.assertEqual(row.fields["links"], links)
            self.assertEqual(row.fields["location"], location)
            self.assertEqual(PublishedEntry.objects.get(entry=row, is_live=True).fields["links"], links)
        self.assertEqual([x["path"] for x in Entry.objects.get(module="Menus", en=MENUS[0][0]).fields["links"]], ["story","products","manufacturing-technology","news"])
        self.assertTrue(PublishedEntry.objects.filter(module="Pages", path="", is_live=True).exists())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(PublishedEntry.objects.exclude(module="Menus").order_by("pk").values()), live_before)
        self.settings.refresh_from_db()
        self.assertFalse(self.settings.active)
        after = self.menus()
        call_command("apply_mivan_client_navigation", apply=True, stdout=result)
        self.assertEqual(self.menus(), after)
        self.assertIn("0 menus updated", result.getvalue())

    def test_unpublished_editor_changes_block_entire_update(self):
        row = Entry.objects.get(module="Menus", en=MENUS[2][0])
        update_entry(row.pk, {"version": row.version, "en": "Unreviewed change"})
        before = self.menus()
        with self.assertRaises(CommandError):
            call_command("apply_mivan_client_navigation", apply=True)
        self.assertEqual(self.menus(), before)
