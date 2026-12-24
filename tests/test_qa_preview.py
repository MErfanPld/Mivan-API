"""QA mode stays isolated, synthetic, noindex, and backward-compatible."""
from io import StringIO
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command,CommandError
from django.test import TestCase,SimpleTestCase,override_settings
from rest_framework.test import APIClient
from config.database_mode import assert_database_mode
from config.database_url import postgres_database_url
from content.models import Entry,PublishedEntry,QAEnvironment
from content.services import update_entry,publish_entry
from content.validation import Conflict
from inquiries.models import Inquiry,InquiryNotice

ENV={"MIVAN_QA_ADMIN_EMAIL":"qa-admin@example.test","MIVAN_QA_ADMIN_PASSWORD":"Synthetic-QA-Pass-0vxz!"}


class DatabaseURLTests(SimpleTestCase):
    def test_tls_required_and_secrets_not_echoed(self):
        db=postgres_database_url("postgresql://test:p%40ss@db.example.test:5432/qa")
        self.assertEqual(db["PASSWORD"],"p@ss")
        self.assertEqual(db["OPTIONS"]["sslmode"],"require")
        for value in ["sqlite:///db","postgresql://test:secret@db.example.test/qa?sslmode=disable",
                      "postgresql://test:secret@db.example.test/qa?options=-o","postgresql://test@db.example.test/qa"]:
            with self.assertRaises(ImproperlyConfigured) as exc:
                postgres_database_url(value)
            self.assertNotIn("secret",str(exc.exception))


@override_settings(QA_MODE=True,QA_STORAGE_KIND="ephemeral-sqlite",PRODUCTION=False)
class QAGuardTests(TestCase):
    def test_refuses_unmarked_existing_data(self):
        get_user_model().objects.create_user(email="existing@example.test")
        with self.assertRaises(CommandError):
            call_command("qa_guard",stdout=StringIO())
        self.assertFalse(QAEnvironment.objects.exists())


@override_settings(QA_MODE=True,QA_STORAGE_KIND="ephemeral-sqlite",PRODUCTION=False,
                   MIVAN_INQUIRY_RECIPIENTS=[])
class QAStackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        capture=StringIO()
        with patch.dict("os.environ",ENV):
            call_command("qa_guard",stdout=capture)
            call_command("bootstrap_qa",publish_seed=True,stdout=capture)
        assert ENV["MIVAN_QA_ADMIN_PASSWORD"] not in capture.getvalue()
        cls.admin=get_user_model().objects.get(email=ENV["MIVAN_QA_ADMIN_EMAIL"])

    def setUp(self):
        cache.clear()
        self.client=APIClient()

    def login(self):
        client=APIClient(enforce_csrf_checks=True)
        token=client.get("/api/v1/auth/csrf/").json()["token"]
        logged=client.post("/api/v1/auth/login/",{"email":ENV["MIVAN_QA_ADMIN_EMAIL"],"password":ENV["MIVAN_QA_ADMIN_PASSWORD"]},format="json",HTTP_X_CSRFTOKEN=token)
        self.assertEqual(logged.status_code,200)
        token=client.get("/api/v1/auth/csrf/").json()["token"]
        return client,token

    def test_bootstrap_seed_boundaries_noindex_and_production_guard(self):
        self.assertEqual(Entry.objects.count(),125)
        self.assertEqual(PublishedEntry.objects.filter(module="Pages",is_live=True).count(),28)
        self.assertEqual(PublishedEntry.objects.filter(module="Sections",is_live=True).count(),30)
        self.assertEqual(PublishedEntry.objects.filter(module="Products",is_live=True).count(),5)
        self.assertFalse(PublishedEntry.objects.filter(module__in=["Specifications","Certificates","Catalogs","SEO","Media","Factory"],is_live=True).exists())
        self.assertFalse(PublishedEntry.objects.filter(module="Sections",path__in=["privacy","terms","cookies"],is_live=True).exists())
        health=self.client.get("/healthz/")
        self.assertEqual(health.json(),{"status":"ok","environment":"qa","storage":"ephemeral-sqlite",
                                       "uploads":False,"inquiries":"synthetic-only","indexable":False})
        self.assertIn("noindex",health["X-Robots-Tag"])
        self.assertIn("no-store",health["Cache-Control"])
        products=self.client.get("/api/v1/content/?module=Products").json()
        self.assertEqual(products["count"],5)
        self.assertTrue(all(item["asset"].startswith("/media/cut-") for item in products["results"]))
        manifest=self.client.get("/api/v1/seo/manifest/").json()
        self.assertFalse(any(page["indexable"] or page["robots"]["follow"] for page in manifest["pages"]))
        self.assertIn("Disallow: /",self.client.get("/api/v1/seo/robots.txt").content.decode())
        self.assertNotIn("<loc>",self.client.get("/api/v1/seo/sitemap.xml").content.decode())
        assert_database_mode()
        with override_settings(PRODUCTION=True,QA_MODE=False):
            with self.assertRaises(ImproperlyConfigured):
                assert_database_mode()

    def test_idempotent_bootstrap_preserves_existing_changes(self):
        item=Entry.objects.get(module="Products",slug="limona")
        revised=update_entry(item.pk,{"en":"QA revised title"})
        old_hash=self.admin.password
        with patch.dict("os.environ",{"MIVAN_QA_ADMIN_EMAIL":"other@example.test","MIVAN_QA_ADMIN_PASSWORD":"NewSynthetic-QA-Secret!"}):
            call_command("bootstrap_qa",publish_seed=True,stdout=StringIO())
        item.refresh_from_db();self.admin.refresh_from_db()
        self.assertEqual(item.en,"QA revised title")
        self.assertEqual(item.version,revised.version)
        self.assertEqual(self.admin.password,old_hash)
        self.assertEqual(get_user_model().objects.count(),1)

    def test_login_patch_version_conflict_logout(self):
        admin,token=self.login()
        self.assertEqual(admin.get("/api/v1/auth/session/").status_code,200)
        item=Entry.objects.get(module="Products",slug="limona")
        url=f"/api/v1/admin/entries/{item.pk}/"
        payload={"en":"QA draft edit","version":item.version}
        updated=admin.patch(url,payload,format="json",HTTP_X_CSRFTOKEN=token)
        self.assertEqual(updated.status_code,200)
        self.assertEqual(updated.data["version"],item.version+1)
        self.assertEqual(admin.patch(url,payload,format="json",HTTP_X_CSRFTOKEN=token).status_code,409)
        self.assertEqual(admin.patch(url,{"en":"x","version":None},format="json",HTTP_X_CSRFTOKEN=token).status_code,400)
        self.assertEqual(admin.patch(url,{"en":"x","version":True},format="json",HTTP_X_CSRFTOKEN=token).status_code,400)
        self.assertEqual(admin.patch(url,{"en":"Legacy update"},format="json",HTTP_X_CSRFTOKEN=token).status_code,200)
        self.assertEqual(admin.post("/api/v1/auth/logout/",{},format="json",HTTP_X_CSRFTOKEN=token).status_code,204)
        self.assertEqual(admin.get("/api/v1/auth/session/").status_code,401)

    def test_only_synthetic_inquiry_and_upload_disabled(self):
        with override_settings(MIVAN_INQUIRY_RECIPIENTS=["notice@example.test"]):
            anon=APIClient(enforce_csrf_checks=True)
            token=anon.get("/api/v1/auth/csrf/").json()["token"]
            payload={"name":"MIVAN QA","email":"qa@example.test","topic":"contact","language":"en","message":"QA test inquiry"}
            self.assertEqual(anon.post("/api/v1/inquiries/",payload,format="json").status_code,403)
            for changed in ({"email":"person@example.org"},{"name":"personal data"},{"message":"ordinary message"}):
                result=anon.post("/api/v1/inquiries/",{**payload,**changed},format="json",HTTP_X_CSRFTOKEN=token)
                self.assertEqual(result.status_code,400)
            result=anon.post("/api/v1/inquiries/",payload,format="json",HTTP_X_CSRFTOKEN=token)
            self.assertEqual(result.status_code,201)
            self.assertEqual(set(result.data),{"id"})
            self.assertEqual(Inquiry.objects.count(),1)
            self.assertEqual(InquiryNotice.objects.count(),0)
        admin,token=self.login()
        url=f"/api/v1/admin/inquiries/{result.data['id']}/"
        self.assertEqual(admin.get(url).status_code,200)
        self.assertEqual(admin.patch(url,{"notes":"QA note"},format="json",HTTP_X_CSRFTOKEN=token).status_code,200)
        self.assertEqual(admin.patch(url,{"notes":"Not a synthetic note"},format="json",HTTP_X_CSRFTOKEN=token).status_code,400)
        upload=admin.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile("test.png",b"data"),"en":"x","ar":"x"},format="multipart",HTTP_X_CSRFTOKEN=token)
        self.assertEqual(upload.status_code,503)

    def test_qa_asset_exception_never_applies_in_production(self):
        item=Entry.objects.get(module="Products",slug="limona")
        revised=update_entry(item.pk,{"asset":"/media/not-allowlisted.webp"})
        with self.assertRaises(Conflict):
            publish_entry(item.pk,revised.version)
        restored=update_entry(item.pk,{"asset":"/media/cut-limona.webp"})
        with override_settings(PRODUCTION=True,QA_MODE=False):
            with self.assertRaises(Conflict):
                publish_entry(item.pk,restored.version)
