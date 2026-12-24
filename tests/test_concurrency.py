from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connection,close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from content.models import PublishedEntry
from content.services import create_entry,publish_entry
from content.validation import Conflict

class ConcurrentPublication(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_publishers_same_version_only_one_wins(self):
        row=create_entry({"module":"Pages","en":"Test","ar":"اختبار","fields":{"path":"race"},"asset":""})
        gate=Barrier(2)
        def run():
            close_old_connections()
            try:
                gate.wait(timeout=10)
                try:
                    publish_entry(row.pk,row.version)
                    return "published"
                except Conflict:
                    return "conflict"
            finally:
                connection.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda _:run(),range(2)))
        self.assertCountEqual(outcomes,["published","conflict"])
        self.assertEqual(PublishedEntry.objects.filter(entry=row,is_live=True).count(),1)
