import io
from django.test import TestCase
from django.core.management import call_command, CommandError
from content.models import Entry, PublishedEntry
from content.services import update_entry

PATHS={"story","company-profile","careers","business-partnerships","contact"}


class CompanyProfileImportTests(TestCase):
    def run_command(self,name,**kwargs):
        out=io.StringIO()
        call_command(name,stdout=out,**kwargs)
        return out.getvalue()

    def test_dry_run_and_safe_install_with_repeat_and_emails(self):
        self.run_command("import_mivan_seed")
        old=Entry.objects.filter(module="Sections",path="story").values_list("pk",flat=True)
        old_ids=list(old)
        other=list(Entry.objects.filter(module="Products").order_by("id").values())
        before=Entry.objects.count()
        self.run_command("apply_mivan_company_profile")
        self.assertEqual(Entry.objects.count(),before)
        self.assertFalse(PublishedEntry.objects.exists())
        self.run_command("apply_mivan_company_profile",apply=True)
        pages=PublishedEntry.objects.filter(module="Pages",is_live=True)
        self.assertEqual(set(pages.values_list("path",flat=True)),PATHS)
        self.assertEqual(len(pages.get(path="company-profile").fields["sections"]),4)
        self.assertEqual(Entry.objects.filter(pk__in=old_ids).count(),len(old_ids))
        self.assertEqual(list(Entry.objects.filter(module="Products").order_by("id").values()),other)
        self.assertFalse(PublishedEntry.objects.filter(module="Settings",is_live=True).exists())
        self.assertTrue(all(not c["approved"] for c in Entry.objects.get(module="Settings").fields["contacts"]))
        self.run_command("apply_mivan_company_profile",apply=True,confirm_contact_emails=True)
        settings=PublishedEntry.objects.get(module="Settings",is_live=True)
        self.assertEqual(len(settings.fields["contacts"]),4)
        self.assertTrue(all(c["approved"] for c in settings.fields["contacts"]))
        self.assertIn("0 changed, 0 published",self.run_command("apply_mivan_company_profile",apply=True,confirm_contact_emails=True))

    def test_refuses_unrelated_pending_editor_changes_atomically(self):
        self.run_command("apply_mivan_company_profile",apply=True,confirm_contact_emails=True)
        row=Entry.objects.get(module="Pages",path="story")
        update_entry(row.pk,{"en":"Unapproved editor change","version":row.version})
        before=list(Entry.objects.order_by("id").values())
        with self.assertRaises(CommandError):
            self.run_command("apply_mivan_company_profile",apply=True,confirm_contact_emails=True)
        self.assertEqual(list(Entry.objects.order_by("id").values()),before)
