import hashlib,tempfile
from pathlib import Path
from django.core.files.uploadedfile import SimpleUploadedFile
from mediafiles.tests import raster
from datetime import timedelta
from django.test import TestCase,override_settings
from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from content.models import Entry,PublishedEntry
from content.services import create_entry,update_entry
from .models import ArticleEditorial,EditorialAudit
from .services import publish_due

def article(slug="new-story"):
    return {"module":"Articles","en":"Title","ar":"العنوان","fields":{"slug":slug,"en":{"topic":"Company News","title":"Title","intro":"Summary","sections":[["Heading","Body"]]},"ar":{"topic":"أخبار الشركة","title":"العنوان","intro":"ملخص","sections":[["عنوان","محتوى"]]}},"asset":""}
def metadata():
    return {"category":"company-news","summary":{"en":"Summary","ar":"ملخص"},"seoTitle":{"en":"Title","ar":"العنوان"},"seoDescription":{"en":"Description","ar":"وصف"}}
class EditorialTest(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        opts=override_settings(PRIVATE_MEDIA_ROOT=Path(self.temp.name),MIVAN_REQUIRE_SCAN=False,MIVAN_CLAMAV_COMMAND="");opts.enable();self.addCleanup(opts.disable)
        self.client=APIClient()
        self.user=get_user_model().objects.create_superuser("editorial@example.com","Not-A-real-Password_11002")
        self.client.force_authenticate(self.user)
        r=self.client.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile("cover.png",raster(),content_type="image/png"),"en":"Cover","ar":"غلاف"},format="multipart")
        self.assertEqual(r.status_code,201,r.data)
        cover=self.client.post(f"/api/v1/admin/entries/{r.data['id']}/publish/",{"version":r.data["version"]},format="json")
        self.assertEqual(cover.status_code,200,cover.data);self.cover=cover.data["id"]
    def path(self,pk,suffix=""):
        return f"/api/v1/admin/editorial/articles/{pk}/"+suffix
    def approve(self,e):
        e.refresh_from_db()
        self.assertEqual(self.client.put(self.path(e.pk),metadata(),format="json").status_code,200)
        self.assertEqual(self.client.post(self.path(e.pk,"approve/"),{"version":e.version},format="json").status_code,200)
    def test_schedule_activation_and_stale(self):
        data=article();data["fields"]["image"]=self.cover;e=create_entry(data)
        self.approve(e)
        scheduled=self.client.post(self.path(e.pk,"schedule/"),{"version":e.version,"scheduledAt":(timezone.now()-timedelta(seconds=1)).isoformat()},format="json")
        self.assertEqual(scheduled.status_code,200,scheduled.data)
        self.assertTrue(PublishedEntry.objects.filter(entry=e,is_live=True).exists())
        cfg=self.client.get("/api/v1/admin/editorial/settings/").data
        self.assertEqual(self.client.put("/api/v1/admin/editorial/settings/",{**cfg,"active":True},format="json").status_code,200)
        public=APIClient().get("/api/v1/editorial/news/").data
        self.assertTrue(public["active"])
        self.assertEqual(len(public["articles"]),1)
        self.assertEqual(public["articles"][0]["editorial"]["category"],"company-news")
        data=article("other");data["fields"]["image"]=self.cover;other=create_entry(data)
        self.approve(other)
        self.assertEqual(self.client.post(self.path(other.pk,"schedule/"),{"version":other.version,"scheduledAt":(timezone.now()+timedelta(hours=1)).isoformat()},format="json").status_code,200)
        update_entry(other.pk,{"en":"Changed"})
        ArticleEditorial.objects.filter(pk=other.pk).update(scheduled_at=timezone.now()-timedelta(seconds=1))
        self.assertFalse(publish_due(other.pk))
        self.assertFalse(PublishedEntry.objects.filter(entry=other,is_live=True).exists())
        self.assertTrue(EditorialAudit.objects.filter(action="schedule_cancelled_stale").exists())
    def test_social_no_external_or_fake(self):
        c=APIClient()
        self.assertEqual(c.get("/api/v1/editorial/social/").data,{"links":[]})
        self.assertIn(c.get("/api/v1/admin/editorial/social/").status_code,(401,403))
        base={"links":[{"platform":"instagram","url":"https://instagram.com.evil.example/fake","position":1,"active":True}]}
        self.assertEqual(self.client.put("/api/v1/admin/editorial/social/",base,format="json").status_code,400)
        base["links"][0]["url"]="https://www.instagram.com/test-brand/"
        self.assertEqual(self.client.put("/api/v1/admin/editorial/social/",base,format="json").status_code,200)
        self.assertEqual(c.get("/api/v1/editorial/social/").data["links"][0]["url"],base["links"][0]["url"])
    @override_settings(MIVAN_EDITORIAL_TOKEN_SHA256=hashlib.sha256(b"test-token-123").hexdigest())
    def test_machine_draft_only(self):
        c=APIClient()
        p="/api/v1/editorial/machine/drafts/"
        data={"article":article(),"editorial":metadata()}
        self.assertEqual(c.post(p,data,format="json").status_code,403)
        c.credentials(HTTP_AUTHORIZATION="Bearer test-token-123")
        result=c.post(p,data,format="json")
        self.assertEqual(result.status_code,201,result.data)
        e=Entry.objects.get(slug="new-story")
        self.assertEqual(e.status,"draft")
        self.assertFalse(PublishedEntry.objects.filter(entry=e).exists())
        self.assertIn(c.post(self.path(e.pk,"approve/"),{"version":e.version},format="json").status_code,(401,403))
        patch={"article":{"version":e.version,"en":"Machine edit"},"editorial":metadata()}
        revised=c.patch(p+str(e.pk)+"/",patch,format="json")
        self.assertEqual(revised.status_code,200,revised.data)
        e.refresh_from_db();self.assertEqual(e.en,"Machine edit")
        data["article"]["module"]="Settings"
        self.assertEqual(c.post(p,data,format="json").status_code,400)

    def test_only_approved_version_and_metadata_public(self):
        data=article();data["fields"]["image"]=self.cover;e=create_entry(data)
        self.assertEqual(self.client.post(self.path(e.pk,"schedule/"),{"version":e.version,"scheduledAt":timezone.now().isoformat()},format="json").status_code,404)
        self.approve(e)
        self.assertEqual(self.client.post(self.path(e.pk,"schedule/"),{"version":e.version,"scheduledAt":timezone.now().isoformat()},format="json").status_code,200)
        cfg=self.client.get("/api/v1/admin/editorial/settings/").data
        self.assertEqual(self.client.put("/api/v1/admin/editorial/settings/",{**cfg,"active":True},format="json").status_code,200)
        changed=metadata();changed["summary"]["en"]="Never leak this draft"
        self.assertEqual(self.client.put(self.path(e.pk),changed,format="json").status_code,200)
        public=APIClient().get("/api/v1/editorial/news/").data
        self.assertEqual(public["articles"][0]["editorial"]["summary"]["en"],"Summary")
        cfg=self.client.get("/api/v1/admin/editorial/settings/").data
        cfg["active"]=False
        self.assertEqual(self.client.put("/api/v1/admin/editorial/settings/",cfg,format="json").status_code,200)
        self.assertEqual(APIClient().get("/api/v1/editorial/news/").data["articles"],[])

    def test_tags_and_distinct_publication_dates(self):
        data=article("tagged-story");data["fields"]["image"]=self.cover;e=create_entry(data)
        meta=metadata();meta["tags"]=[{"en":"Oman","ar":"عمان","fr":"Oman","ru":"Оман"}]
        path=self.path(e.pk)
        duplicated={**meta,"tags":meta["tags"]+meta["tags"]}
        self.assertEqual(self.client.put(path,duplicated,format="json").status_code,400)
        self.assertEqual(self.client.put(path,{**meta,"tags":[{"en":"Oman"}]},format="json").status_code,400)
        self.assertEqual(self.client.put(path,meta,format="json").status_code,200)
        self.assertEqual(self.client.post(path+"approve/",{"version":e.version},format="json").status_code,200)
        self.assertEqual(self.client.post(path+"schedule/",{"version":e.version,"scheduledAt":timezone.now().isoformat()},format="json").status_code,200)
        cfg=self.client.get("/api/v1/admin/editorial/settings/").data
        self.assertEqual(self.client.put("/api/v1/admin/editorial/settings/",{**cfg,"active":True},format="json").status_code,200)
        first=APIClient().get("/api/v1/editorial/news/").data["articles"][0]["editorial"]
        self.assertEqual(first["tags"],meta["tags"])
        self.assertEqual(first["publishedAt"],first["updatedAt"])
        e.refresh_from_db()
        revised={**meta,"tags":[{"en":"Innovation","ar":"الابتكار"}],"modules":{"tags":False,"cover":False}}
        self.assertEqual(self.client.put(path,revised,format="json").status_code,200)
        public=APIClient().get("/api/v1/editorial/news/").data["articles"][0]["editorial"]
        self.assertEqual(public["tags"],first["tags"])
        self.assertEqual(public["updatedAt"],first["updatedAt"])
        self.assertEqual(self.client.post(path+"approve/",{"version":e.version},format="json").status_code,200)
        self.assertEqual(self.client.post(path+"schedule/",{"version":e.version,"scheduledAt":timezone.now().isoformat()},format="json").status_code,200)
        revised_public=APIClient().get("/api/v1/editorial/news/").data["articles"][0]["editorial"]
        self.assertEqual(revised_public["publishedAt"],first["publishedAt"])
        self.assertGreater(revised_public["updatedAt"],first["updatedAt"])
        self.assertEqual(revised_public["tags"][0]["en"],"Innovation")
        self.assertFalse(revised_public["modules"]["tags"])
        self.assertFalse(revised_public["modules"]["cover"])
