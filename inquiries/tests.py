from io import StringIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import Role
from .models import Inquiry, InquiryNotice


@override_settings(MIVAN_INQUIRY_RECIPIENTS=[])
class InquiryAPITests(TestCase):
    payload = {"name":"  Sample Name  ","email":"sample@example.test","topic":"contact","language":"en","message":"  Sample contact message.  "}

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        manager_role = Role.objects.create(name="Inquiry specialist", name_ar="اختصاصي", permissions=["inquiries.manage"])
        cls.manager = User.objects.create_user(email="manager@example.test")
        cls.manager.roles.set([manager_role])
        cls.viewer = User.objects.create_user(email="viewer@example.test")
        cls.viewer.roles.clear()
        cls.base = "/api/v1/inquiries/"
        cls.admin = "/api/v1/admin/inquiries/"

    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def submit(self):
        response = self.client.post(self.base, self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(set(response.data), {"id"})
        return response.data["id"]

    def manager_client(self):
        client = APIClient()
        client.force_authenticate(self.manager)
        return client

    def test_submit_receipt_only_and_no_readback(self):
        receipt = self.submit()
        row = Inquiry.objects.get(pk=receipt)
        self.assertEqual(row.name, "Sample Name")
        self.assertEqual(row.message, "Sample contact message.")
        self.assertEqual(row.status, "new")
        self.assertEqual(row.notes, "")
        self.assertEqual(InquiryNotice.objects.count(), 0)
        self.assertEqual(self.client.get(self.base).status_code, 405)
        self.assertEqual(self.client.get(self.base + receipt + "/").status_code, 404)
        deny = self.client.get(self.admin + receipt + "/")
        self.assertIn(deny.status_code, (401, 403))
        self.assertIn("no-store", deny["Cache-Control"])

    def test_validation_and_mass_assignment(self):
        invalid_payloads = [
            {"name":" "}, {"email":"not-email"}, {"topic":"other"},
            {"language":"fa"}, {"message":"no"}, {"name":"x"*91},
            {"message":"m"*2001}, {"status":"closed"}, {"notes":"staff"},
            {"assignee":str(self.manager.pk)}, {"name":123}, {"name":"line\nreturn"}, {"message":"nul\x00data"},
        ]
        for change in invalid_payloads:
            cache.clear()
            with self.subTest(change=list(change.keys())):
                response = self.client.post(self.base, {**self.payload, **change}, format="json")
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Inquiry.objects.count(), 0)

    def test_public_csrf_and_five_per_hour_throttle(self):
        c = APIClient(enforce_csrf_checks=True)
        self.assertEqual(c.post(self.base, self.payload, format="json").status_code, 403)
        token = c.get("/api/v1/auth/csrf/").json()["token"]
        for _ in range(5):
            self.assertEqual(c.post(self.base, self.payload, format="json", HTTP_X_CSRFTOKEN=token).status_code, 201)
        reject = c.post(self.base, self.payload, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(reject.status_code, 429)
        self.assertIn("no-store", reject["Cache-Control"])
        self.assertEqual(Inquiry.objects.count(), 5)

    def test_admin_permissions_filter_assignment_and_delete(self):
        receipt = self.submit()
        other = APIClient()
        other.force_authenticate(self.viewer)
        self.assertEqual(other.get(self.admin).status_code, 403)
        self.assertEqual(other.patch(self.admin + receipt + "/", {"notes":"x"}, format="json").status_code, 403)
        self.assertEqual(other.delete(self.admin + receipt + "/").status_code, 403)
        c = self.manager_client()
        self.assertEqual(c.get(self.admin + "?status=bogus").status_code, 400)
        self.assertEqual(c.get(self.admin + "?page_size=101").status_code, 400)
        self.assertEqual(c.get(self.admin + "?ordering=email").status_code, 400)
        self.assertEqual(c.get(self.admin + "?topic=trade").data["count"], 0)
        listing = c.get(self.admin + "?status=new&search=Sample")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 1)
        self.assertIn("no-store", listing["Cache-Control"])
        detail = self.admin + receipt + "/"
        self.assertEqual(c.patch(detail, {"assignee":str(self.viewer.pk)}, format="json").status_code, 400)
        self.assertEqual(c.patch(detail, {"status":"assigned"}, format="json").status_code, 400)
        updated = c.patch(detail, {"assignee":str(self.manager.pk),"notes":"Internal note"}, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["status"], "assigned")
        self.assertEqual(updated.data["assignee"], str(self.manager.pk))
        self.assertEqual(updated.data["notes"], "Internal note")
        self.assertEqual(c.patch(detail, {"id":receipt}, format="json").status_code, 400)
        self.assertEqual(c.patch(detail, {"status":"closed"}, format="json").data["status"], "closed")
        self.assertEqual(c.delete(detail).status_code, 204)
        self.assertFalse(Inquiry.objects.filter(pk=receipt).exists())

    @override_settings(MIVAN_INQUIRY_RECIPIENTS=["test-notices@example.test"], EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_notification_outbox_retry_without_pii(self):
        receipt = self.submit()
        row = InquiryNotice.objects.get(inquiry_id=receipt)
        self.assertIsNone(row.delivered_at)
        with patch("inquiries.management.commands.send_inquiry_notices.send_mail", side_effect=RuntimeError("test mail failure")):
            call_command("send_inquiry_notices", stdout=StringIO())
        row.refresh_from_db()
        self.assertEqual(row.attempts, 1)
        self.assertGreater(row.next_attempt_at, timezone.now())
        self.assertIsNone(row.delivered_at)
        row.next_attempt_at = timezone.now()
        row.save(update_fields=["next_attempt_at"])
        call_command("send_inquiry_notices", stdout=StringIO())
        row.refresh_from_db()
        self.assertIsNotNone(row.delivered_at)
        self.assertEqual(row.attempts, 2)
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn(receipt, body)
        self.assertNotIn("sample@example.test", body)
        self.assertNotIn("Sample Name", body)
        self.assertNotIn("Sample contact message", body)
        call_command("send_inquiry_notices", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)

    def test_admin_can_create_correct_inquiry(self):
        c = self.manager_client()
        response = c.post(self.admin, self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(c.get(self.admin + response.data["id"] + "/").data["name"], "Sample Name")


@override_settings(MIVAN_INQUIRY_RECIPIENTS=[], MIVAN_TRADE_INQUIRY_RECIPIENTS=[])
class TradeInquiryTests(TestCase):
    payload = InquiryAPITests.payload
    setUp = InquiryAPITests.setUp
    manager_client = InquiryAPITests.manager_client
    @classmethod
    def setUpTestData(cls):
        InquiryAPITests.setUpTestData.__func__(cls)
        from content.models import Entry, PublishedEntry

        def record(module, slug, label, **fields):
            entry = Entry.objects.create(module=module, slug=slug, en=label, ar=label,
                fields={"approved":True, "enabled":True, "display":"auto", **fields})
            PublishedEntry.objects.create(entry=entry, module=module, slug=slug,
                en=label, ar=label, fields=entry.fields, version=1)
            return str(entry.pk)

        cls.catalog_group = record("CatalogGroups", "test-group", "Test group")
        cls.product = record("CatalogProducts", "test-product", "Test product", group=cls.catalog_group)
        cls.sku = record("CatalogSKUs", "test-sku", "Test SKU", product=cls.product,
            packaging={"en":"Glass bottle","ar":"زجاجة"}, volume=330)
        other_product = record("CatalogProducts", "other-product", "Other product", group=cls.catalog_group)
        cls.other_sku = record("CatalogSKUs", "other-sku", "Other SKU", product=other_product)

    def trade_payload(self):
        return {**self.payload, "topic":"trade", "tradeDetails":{
            "companyName":"Test Company", "position":"Buyer", "countryMarket":"Test market",
            "businessType":"Wholesale", "phoneNumber":"+123 4567", "estimatedOrderQuantity":"100 cases",
            "productId":self.product, "skuId":self.sku,
        }}

    def test_structured_trade_receipt_and_private_immutable_snapshot(self):
        payload = self.trade_payload()
        response = self.client.post(self.base, payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(set(response.data), {"id"})
        detail_url = self.admin + response.data["id"] + "/"
        row = Inquiry.objects.get(pk=response.data["id"])
        self.assertEqual(row.trade_details["productName"]["en"], "Test product")
        self.assertEqual(row.trade_details["skuCode"], "test-sku")
        self.assertEqual(row.trade_details["packaging"]["en"], "Glass bottle")
        self.assertEqual(row.trade_details["volume"], 330)
        c = self.manager_client()
        self.assertEqual(c.get(detail_url).data["tradeDetails"], row.trade_details)
        self.assertEqual(c.get(self.admin+"?search=Test%20Company").data["count"],1)
        self.assertEqual(c.get(self.admin+"?search=test-sku").data["count"],1)
        self.assertEqual(self.client.get(detail_url).status_code, 401)
        self.assertEqual(c.patch(detail_url, {"tradeDetails":{}}, format="json").status_code,400)
        self.assertEqual(c.patch(detail_url, {"topic":"contact"}, format="json").status_code,400)
        self.assertEqual(c.patch(detail_url, {"notes":"Reviewed"}, format="json").status_code,200)
        row.refresh_from_db()
        self.assertEqual(row.trade_details["skuId"], self.sku)

    def test_structured_trade_rejects_spoofing_mismatch_hidden_and_invalid_fields(self):
        from content.models import PublishedEntry
        cases = [
            {"skuId":self.other_sku}, {"productName":"spoof"}, {"skuCode":"spoof"},
            {"companyName":123}, {"phoneNumber":"abc123"}, {"position":"test\nnew"},
            {"estimatedOrderQuantity":""}, {"productId":"not-uuid"},
        ]
        for change in cases:
            cache.clear()
            payload = self.trade_payload()
            payload["tradeDetails"].update(change)
            response = self.client.post(self.base,payload,format="json")
            self.assertEqual(response.status_code,400,(change,response.data))
        cache.clear()
        group = PublishedEntry.objects.get(entry_id=self.catalog_group)
        fields={**group.fields,"display":"hide"}
        PublishedEntry.objects.filter(pk=group.pk).update(fields=fields)
        response=self.client.post(self.base,self.trade_payload(),format="json")
        self.assertEqual(response.status_code,400,response.data)
        self.assertEqual(Inquiry.objects.count(),0)

    @override_settings(MIVAN_INQUIRY_RECIPIENTS=["general@example.test"],
        MIVAN_TRADE_INQUIRY_RECIPIENTS=["sales@example.test"],
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_trade_notice_only_configured_sales_without_pii(self):
        response=self.client.post(self.base,self.trade_payload(),format="json")
        self.assertEqual(response.status_code,201,response.data)
        receipt=response.data["id"]
        self.assertTrue(InquiryNotice.objects.filter(inquiry_id=receipt).exists())
        with override_settings(MIVAN_TRADE_INQUIRY_RECIPIENTS=[]):
            call_command("send_inquiry_notices",stdout=StringIO())
            notice=InquiryNotice.objects.get(inquiry_id=receipt)
            self.assertIsNone(notice.delivered_at)
            self.assertEqual(len(mail.outbox),0)
        call_command("send_inquiry_notices",stdout=StringIO())
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(mail.outbox[0].to,["sales@example.test"])
        self.assertIn(receipt,mail.outbox[0].body)
        self.assertNotIn("Test Company",mail.outbox[0].body)
        self.assertNotIn("Test product",mail.outbox[0].body)

    @override_settings(MIVAN_INQUIRY_RECIPIENTS=["general@example.test"])
    def test_structured_trade_remains_in_private_inbox_without_sales_config(self):
        response=self.client.post(self.base,self.trade_payload(),format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(InquiryNotice.objects.count(),0)
        self.assertEqual(Inquiry.objects.count(),1)
