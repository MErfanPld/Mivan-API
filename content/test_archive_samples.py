from django.test import TestCase
from django.core.management import call_command
from content.models import Entry,PublishedEntry
from content.services import update_entry,publish_entry
from content.validation import Conflict
from content.views import result_list

class ArchiveSampleTests(TestCase):
    def test_archive_only_original_sample_drafts_and_restore(self):
        call_command("import_mivan_seed")
        dummy=Entry.objects.filter(module="Sections",version=1).first()
        self.assertIsNotNone(dummy)
        modified=Entry.objects.filter(module="Sections",version=1).exclude(pk=dummy.pk).first()
        update_entry(modified.pk,{"en":"Client supplied replacement","version":modified.version})
        pages=list(Entry.objects.filter(module="Pages").values())
        before=Entry.objects.count()
        call_command("archive_mivan_samples")
        self.assertEqual(Entry.objects.filter(status="archived").count(),0)
        call_command("archive_mivan_samples",apply=True)
        self.assertEqual(Entry.objects.count(),before)
        self.assertEqual(list(Entry.objects.filter(module="Pages").values()),pages)
        dummy.refresh_from_db();modified.refresh_from_db()
        self.assertEqual(dummy.status,"archived");self.assertEqual(modified.status,"draft")
        version=dummy.version
        call_command("archive_mivan_samples",apply=True);dummy.refresh_from_db()
        self.assertEqual(dummy.version,version)
        q={"module":"Sections","page":1,"page_size":100,"ordering":"en"}
        self.assertNotIn(str(dummy.pk),[x["id"] for x in result_list(q,public=False)["results"]])
        self.assertIn(str(dummy.pk),[x["id"] for x in result_list({**q,"status":"archived"},public=False)["results"]])
        with self.assertRaises(Conflict):publish_entry(dummy.pk,dummy.version)
        restored=update_entry(dummy.pk,{"version":dummy.version,"en":dummy.en})
        self.assertEqual(restored.status,"draft")
