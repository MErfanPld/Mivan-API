import tempfile
from pathlib import Path
from django.test import TestCase,override_settings
from django.core.management import call_command
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from accounts.models import Account,Role
from .models import Entry,PublishedEntry
from .services import create_entry,publish_entry,update_entry
from .validation import Invalid,Conflict
from .catalog import visible_catalog_ids
from mediafiles.tests import sample_pdf

L={"en":"Synthetic test value","ar":"قيمة تجريبية","fr":"Test","ru":"Тест"}

def make(module,slug,**fields):
    return create_entry({"module":module,"en":"synthetic "+slug,"ar":"اختبار","fr":"Test","ru":"Тест","fields":{"slug":slug,**fields},"asset":""})
def pub(row):return publish_entry(row.pk,row.version)
def active(module,slug,**fields):return pub(make(module,slug,approved=True,**fields))
def sku(product,slug="planned",**extra):
    d=dict(product=str(product.pk),approved=True,skuCode="TEST-A",volume=250,servingSize=250,servingsPerContainer=1,packaging=L,ingredients=L,allergens=L,warnings=L,country=L,nutrition=[{"name":L,"unit":"g","per100":2,"perServing":5}]);d.update(extra)
    return make("CatalogSKUs",slug,**d)

class CatalogTests(TestCase):
    def setUp(self):cache.clear()
    def test_seed_dry_run_idempotent_only_taxonomy_public(self):
        call_command("import_catalog_brief",publish_taxonomy=True)
        self.assertEqual(Entry.objects.count(),0)
        call_command("import_catalog_brief",publish_taxonomy=True,apply=True)
        self.assertEqual(Entry.objects.filter(module="CatalogGroups").count(),6)
        self.assertEqual(Entry.objects.filter(module="CatalogProducts").count(),52)
        self.assertEqual(PublishedEntry.objects.filter(is_live=True).count(),12)
        before=list(Entry.objects.values())
        call_command("import_catalog_brief",publish_taxonomy=True,apply=True)
        self.assertEqual(before,list(Entry.objects.values()))
    def test_group_scope_immutable_graph_and_visibility(self):
        group=active("CatalogGroups","one")
        other=active("CatalogGroups","two")
        sub=active("CatalogSubgroups","sub",group=str(group.pk))
        brand=active("CatalogBrands","brand",group=str(group.pk),subgroup=str(sub.pk))
        with self.assertRaises(Invalid):make("CatalogProducts","oops",group=str(other.pk),subgroup=str(sub.pk))
        draft=make("CatalogProducts","a",group=str(group.pk),subgroup=str(sub.pk),brand=str(brand.pk),description=L)
        with self.assertRaises(Conflict):pub(draft)
        product=pub(update_entry(draft.pk,{"fields":{**draft.fields,"approved":True}}))
        self.assertEqual(product.path,"products/one/sub/brand/brand/product/a")
        record=pub(sku(product))
        api=APIClient()
        self.assertEqual(api.get("/api/v1/content/?module=CatalogSKUs").data["count"],1)
        group=update_entry(group.pk,{"fields":{**group.fields,"enabled":False}})
        self.assertIn(str(record.pk),visible_catalog_ids()) # draft doesn't affect public
        group=pub(group)
        self.assertNotIn(str(record.pk),visible_catalog_ids())
        self.assertEqual(api.get("/api/v1/content/?module=CatalogSKUs").data["count"],0)
        group=pub(update_entry(group.pk,{"fields":{**group.fields,"enabled":True}}))
        self.assertIn(str(record.pk),visible_catalog_ids())
    def test_sku_validation_and_safe_menu_paths(self):
        group=active("CatalogGroups","one")
        product=active("CatalogProducts","a",group=str(group.pk),description=L)
        with self.assertRaises(Conflict):pub(make("CatalogSKUs","unapproved",product=str(product.pk)))
        incomplete=make("CatalogSKUs","incomplete",product=str(product.pk),approved=True,skuCode="TEST-INCOMPLETE")
        with self.assertRaises(Conflict):pub(incomplete)
        with self.assertRaises(Invalid):sku(product,"wrong",modules={"nutrition":"hide"})
        pub(sku(product))
        with self.assertRaises(Conflict):sku(product,"duplicate")
        with self.assertRaises(Invalid):sku(product,"gtin",skuCode="TEST-B",barcode="12345678")
        menu=create_entry({"module":"Menus","en":"Menu","ar":"قائمة","asset":"","fields":{"location":"header","links":[{"path":"products","enabled":True},{"path":"news","enabled":False}]}})
        pub(menu)
        with self.assertRaises(Invalid):create_entry({"module":"Menus","en":"Menu","ar":"قائمة","asset":"","fields":{"location":"header","links":[{"path":"unknown-page","enabled":False}]}})
    def test_optional_modules_are_validated_and_public_projection_honors_flags(self):
        group=active("CatalogGroups","one")
        bad={"label":L,"url":"javascript:alert(1)","approved":True}
        with self.assertRaises(Invalid):make("CatalogProducts","bad",group=str(group.pk),whereToBuy=[bad])
        with self.assertRaises(Invalid):make("CatalogProducts","bad",group=str(group.pk),faq=[{"question":L}])
        links=[{"label":L,"url":"https://example.test/retailer","approved":True},
               {"label":L,"url":"https://example.test/draft","approved":False}]
        product=active("CatalogProducts","a",group=str(group.pk),description=L,faq=[{"question":L,"answer":L}],whereToBuy=links,modules={"faq":"hide"})
        public=APIClient().get("/api/v1/content/?module=CatalogProducts").data["results"][0]["fields"]
        self.assertNotIn("faq",public)
        self.assertEqual(len(public["whereToBuy"]),1)
        self.assertTrue(public["whereToBuy"][0]["approved"])
        self.assertEqual(len(Entry.objects.get(pk=product.pk).fields["whereToBuy"]),2)
        record=pub(sku(product,faq=[{"question":L,"answer":L}],whereToBuy=links,modules={"whereToBuy":"hide"}))
        public=APIClient().get("/api/v1/content/?module=CatalogSKUs").data["results"][0]["fields"]
        self.assertNotIn("whereToBuy",public);self.assertEqual(len(public["faq"]),1)
    @override_settings(MIVAN_REQUIRE_SCAN=False,MIVAN_CLAMAV_COMMAND="")
    def test_certificate_and_serving_media_require_verified_matching_assets(self):
        import io
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp,override_settings(PRIVATE_MEDIA_ROOT=Path(tmp)):
            group=active("CatalogGroups","one")
            uploader=Account.objects.create_user(email="upload@example.test")
            uploader.roles.add(Role.objects.get(name="Site Manager"))
            client=APIClient();client.force_authenticate(uploader)
            def upload(name,data,mime):
                result=client.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile(name,data,content_type=mime),"en":"Test","ar":"اختبار"},format="multipart")
                self.assertEqual(result.status_code,201,result.data)
                return Entry.objects.get(pk=result.data["id"])
            pdf=upload("test.pdf",sample_pdf(),"application/pdf")
            with self.assertRaises(Invalid):make("CatalogProducts","bad",group=str(group.pk),servingMedia=str(pdf.pk))
            img=io.BytesIO();Image.new("RGB",(32,32),(20,30,40)).save(img,format="PNG")
            photo=upload("test.png",img.getvalue(),"image/png")
            with self.assertRaises(Invalid):make("CatalogProducts","bad",group=str(group.pk),video=str(photo.pk))
            pdf=pub(pdf);photo=pub(photo)
            cert=create_entry({"module":"Certificates","en":"Test Certificate","ar":"شهادة اختبار","asset":"","fields":{"approved":True,"issuer":"Synthetic issuer","language":"en","pdf":str(pdf.pk)}})
            draft=make("CatalogProducts","a",group=str(group.pk),description=L,approved=True,certificates=[str(cert.pk)],servingMedia=str(photo.pk))
            with self.assertRaises(Conflict):pub(draft)
            pub(cert);product=pub(draft)
            public=APIClient().get("/api/v1/content/?module=CatalogProducts").data["results"][0]["fields"]
            self.assertEqual(public["certificates"],[str(cert.pk)]);self.assertEqual(public["servingMedia"],str(photo.pk))
            pub(update_entry(product.pk,{"fields":{**product.fields,"modules":{"certifications":"hide","serving":"hide"}}}))
            public=APIClient().get("/api/v1/content/?module=CatalogProducts").data["results"][0]["fields"]
            self.assertNotIn("certificates",public);self.assertNotIn("servingMedia",public)
    @override_settings(MIVAN_REQUIRE_SCAN=False,MIVAN_CLAMAV_COMMAND="")
    def test_restricted_document_real_upload_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp,override_settings(PRIVATE_MEDIA_ROOT=Path(tmp)):
            group=active("CatalogGroups","one")
            product=active("CatalogProducts","a",group=str(group.pk),description=L)
            item=pub(sku(product))
            user=Account.objects.create_user(email="u@example.test")
            role=Role.objects.get(name="Site Manager")
            user.roles.add(role)
            admin=APIClient();admin.force_authenticate(user)
            result=admin.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile("test.pdf",sample_pdf(),content_type="application/pdf"),"en":"Test","ar":"اختبار"},format="multipart")
            self.assertEqual(result.status_code,201,result.data)
            media=Entry.objects.get(pk=result.data["id"])
            doc=make("CatalogDocuments","restricted",sku=str(item.pk),document=str(media.pk),access="restricted",approved=True)
            with self.assertRaises(Conflict):pub(media)
            doc=pub(doc)
            # Normal product and media editors may not enumerate or retrieve restricted files.
            self.assertEqual(admin.get("/api/v1/admin/entries/?module=CatalogDocuments").data["count"],0)
            self.assertEqual(admin.get("/api/v1/admin/entries/?module=Media").data["count"],0)
            self.assertEqual(admin.get(f"/api/v1/admin/entries/{doc.pk}/").status_code,403)
            self.assertEqual(admin.get(f"/api/v1/admin/entries/{media.pk}/").status_code,403)
            self.assertEqual(admin.get(media.asset).status_code,404)
            outsider=APIClient()
            self.assertEqual(outsider.get(media.asset).status_code,404)
            self.assertEqual(outsider.get("/api/v1/content/?module=CatalogDocuments").data["count"],0)
            partner=Account.objects.create_user(email="p@example.test")
            partner.roles.set([Role.objects.create(name="Qualified",name_ar="شريك",permissions=["catalog.restricted"])])
            partner_client=APIClient();partner_client.force_authenticate(partner)
            self.assertEqual(partner_client.get("/api/v1/catalog/restricted-documents/").status_code,403)
            self.assertEqual(partner_client.get(media.asset).status_code,404)
            partner.roles.set([Role.objects.get(name="Super Admin")])
            listed=partner_client.get("/api/v1/catalog/restricted-documents/").data["results"][0]
            self.assertEqual(listed["id"],str(doc.pk));self.assertEqual(listed["skuCode"],"TEST-A")
            res=partner_client.get(media.asset);self.assertEqual(res.status_code,200);self.assertIn("no-store",res["Cache-Control"])
            self.assertTrue(b"".join(res.streaming_content).startswith(b"%PDF"))
            pub(update_entry(group.pk,{"fields":{**group.fields,"enabled":False}}))
            self.assertEqual(partner_client.get("/api/v1/catalog/restricted-documents/").data["results"],[])
