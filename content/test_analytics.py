from datetime import datetime, date, timedelta, timezone as utc_zone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature, override_settings
from accounts.models import Role
from .analytics import increment, current_day
from .models import DailyPageViews, Entry, PublishedEntry

POST = "/api/v1/analytics/pageview/"
GET = "/api/v1/admin/analytics/pageviews/"
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
PASSWORD = "QA-Only-Analytics-Mivan!2026"


class PageviewsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.admin = user.objects.create_superuser("analytics-admin@example.test", PASSWORD)
        cls.viewer = user.objects.create_user("analytics-reader@example.test", PASSWORD)
        cls.denied = user.objects.create_user("analytics-no-access@example.test", PASSWORD)
        # Default users may inherit seeded Viewer, so explicitly exercise each role.
        read_role = Role.objects.create(name="Analytics reader", permissions=["content.read"])
        deny_role = Role.objects.create(name="Analytics denied", permissions=["inquiries.manage"])
        cls.viewer.roles.set([read_role])
        cls.denied.roles.set([deny_role])

    def setUp(self):
        cache.clear()
        DailyPageViews.objects.all().delete()
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/api/v1/auth/csrf/")
        self.token = self.client.cookies["csrftoken"].value

    def hit(self, payload=None, *, csrf=True, **headers):
        default = {"HTTP_USER_AGENT": BROWSER, "HTTP_SEC_FETCH_SITE": "same-origin"}
        default.update(headers)
        if csrf:
            default["HTTP_X_CSRFTOKEN"] = self.token
        return self.client.post(POST, payload if payload is not None else {"language": "en", "path": ""}, content_type="application/json", **default)

    def test_anonymous_counted_atomically_and_only_day_count_persisted(self):
        for language, path in [("en", ""), ("ar", "story"), ("fr", "products"), ("ru", "news")]:
            response = self.hit({"language": language, "path": path})
            self.assertEqual(response.status_code, 204, response.content)
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(list(DailyPageViews.objects.values()), [{"day": current_day(), "views": 4}])
        self.assertEqual({f.name for f in DailyPageViews._meta.fields}, {"day", "views"})
        self.assertNotIn("sessionid", self.client.cookies)

    def test_reject_invalid_fields_locales_routes_and_csrf(self):
        self.assertEqual(self.hit(csrf=False).status_code, 403)
        self.assertEqual(self.hit(HTTP_ORIGIN="https://evil.example").status_code, 403)
        self.assertEqual(self.hit(HTTP_SEC_FETCH_SITE="cross-site").status_code, 403)
        for data in [
            {"path": "story"},
            {"path": "story", "language": "de"},
            {"path": "story", "language": ["en"]},
            {"path": "story", "language": "en", "ip": "192.0.2.10"},
            {"path": "story", "language": "en", "userId": "example"},
            {"path": "api/v1/auth/session", "language": "en"},
            {"path": "dashboard", "language": "en"},
            {"path": "admin/secret", "language": "en"},
            {"path": "story?secret=e", "language": "en"},
            {"path": "products/fake", "language": "en"},
            {"path": "gallery", "language": "en"},
            {"path": "story/../news", "language": "en"},
            {"path": "//example.com", "language": "en"},
            {"path": "news/unpublished-article", "language": "en"},
            {"path": "x" * 256, "language": "en"},
        ]:
            with self.subTest(data=data):
                self.assertEqual(self.hit(data).status_code, 400)
        self.assertFalse(DailyPageViews.objects.exists())

    def test_bot_preload_and_unauthenticated_no_data_written(self):
        for headers in [
            {"HTTP_USER_AGENT": "Googlebot/2.1"},
            {"HTTP_USER_AGENT": "Mozilla/5.0 HeadlessChrome/130"},
            {"HTTP_USER_AGENT": "undici"},
            {"HTTP_USER_AGENT": ""},
            {"HTTP_PURPOSE": "prefetch"},
            {"HTTP_SEC_PURPOSE": "prefetch;prerender"},
        ]:
            self.assertEqual(self.hit(**headers).status_code, 204)
        self.assertFalse(DailyPageViews.objects.exists())

    def test_public_catalog_group_route_requires_visible_snapshot(self):
        fields = {"slug": "functional-test", "approved": True, "enabled": True, "display": "auto"}
        entry = Entry.objects.create(module="CatalogGroups", en="Test", ar="اختبار", fields=fields, slug="functional-test", path="products/functional-test")
        snap = PublishedEntry.objects.create(entry=entry, module=entry.module, en=entry.en, ar=entry.ar, fields=fields, slug=entry.slug, path=entry.path, version=1)
        self.assertEqual(self.hit({"path": entry.path, "language": "ar"}).status_code, 204)
        snap.is_live = False
        snap.save(update_fields=["is_live"])
        cache.clear()
        self.assertEqual(self.hit({"path": entry.path, "language": "ar"}).status_code, 400)
        self.assertEqual(DailyPageViews.objects.get().views, 1)

    def test_rate_limit_preserves_aggregate(self):
        # Actual limiter uses 600/min; exercise the exact throttle class with
        # a small isolated limit so the regression is quick.
        with patch("content.analytics.PageviewThrottle.get_rate", return_value="2/min"):
            self.assertEqual(self.hit().status_code, 204)
            self.assertEqual(self.hit().status_code, 204)
            self.assertEqual(self.hit().status_code, 429)
        self.assertEqual(DailyPageViews.objects.get().views, 2)

    def test_report_permissions_timezone_zeros_and_since(self):
        now = datetime(2026, 12, 31, 21, 15, tzinfo=utc_zone.utc)
        with patch("content.analytics.timezone.now", return_value=now):
            # Midnight occurred in Oman an hour and fifteen minutes earlier.
            today = date(2027, 1, 1)
            self.assertEqual(current_day(), today)
            DailyPageViews.objects.create(day=today - timedelta(days=4), views=0)
            increment(today - timedelta(days=2))
            increment(today - timedelta(days=2))
            increment(today)
            self.assertEqual(self.client.get(GET).status_code, 401)
            self.client.force_login(self.denied)
            self.assertEqual(self.client.get(GET).status_code, 403)
            self.client.force_login(self.viewer)
            response = self.client.get(GET + "?days=7")
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body["timezone"], "Asia/Muscat")
            self.assertEqual(body["since"], "2026-12-28")
            self.assertEqual(body["today"], 1)
            self.assertEqual([x["views"] for x in body["days"]], [0, 0, 0, 0, 2, 0, 1])
            self.assertEqual(body["days"][0]["date"], "2026-12-26")
            self.assertEqual(body["days"][-1]["date"], "2027-01-01")
            self.assertIn("no-store", response.headers["Cache-Control"])
            for query in ["days=0", "days=91", "days=1.5", "days=1&days=2", "unknown=1"]:
                self.assertEqual(self.client.get(GET+"?"+query).status_code, 400)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(GET+"?days=1").json()["days"], [{"date":"2027-01-01", "views":1}])


class ConcurrentAnalytics(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_first_hit_and_increments(self):
        day = date(2030, 1, 1)
        gate = Barrier(4)
        def run(_):
            close_old_connections()
            try:
                gate.wait(timeout=10)
                for _ in range(8):
                    increment(day)
            finally:
                connection.close()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run, range(4)))
        self.assertEqual(DailyPageViews.objects.get(day=day).views, 32)
