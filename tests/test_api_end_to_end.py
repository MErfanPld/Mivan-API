"""Cross-app contract checks, including real session-cookie/CSRF flow."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase,Client,override_settings
from django.test.utils import CaptureQueriesContext
from PIL import Image
from accounts.models import Role

PASSWORD="QA-Only-Mivan!2026-Excellent"
@override_settings(MIVAN_REQUIRE_SCAN=False,MIVAN_CLAMAV_COMMAND="",MIVAN_INQUIRY_RECIPIENTS=[])
class APIEndToEnd(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.admin=User.objects.create_superuser("qa-admin@example.test",PASSWORD)
        cls.viewer=User.objects.create_user("qa-viewer@example.test",PASSWORD)
    def setUp(self):
        cache.clear()
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.override=override_settings(PRIVATE_MEDIA_ROOT=Path(directory.name))
        self.override.enable()
        self.addCleanup(self.override.disable)
    def csrf(self,client):
        r=client.get("/api/v1/auth/csrf/")
        self.assertEqual(r.status_code,200)
        return client.cookies["csrftoken"].value
    def json_call(self,client,method,url,payload=None,with_csrf=True):
        opts={}
        if with_csrf and "csrftoken" in client.cookies:
            opts["HTTP_X_CSRFTOKEN"]=client.cookies["csrftoken"].value
        if payload is not None:
            opts["data"]=json.dumps(payload)
            opts["content_type"]="application/json"
        return getattr(client,method)(url,**opts)
    def login(self,client,email):
        self.csrf(client)
        r=self.json_call(client,"post","/api/v1/auth/login/",{"email":email,"password":PASSWORD})
        self.assertEqual(r.status_code,200,r.content)
        return r.json()
    def entry(self,client,module,en,ar,fields,asset=""):
        r=self.json_call(client,"post","/api/v1/admin/entries/",{"module":module,"en":en,"ar":ar,"fields":fields,"asset":asset})
        self.assertEqual(r.status_code,201,r.content)
        return r.json()
    def publish(self,client,entry):
        r=self.json_call(client,"post",f"/api/v1/admin/entries/{entry['id']}/publish/",{"version":entry["version"]})
        self.assertEqual(r.status_code,200,r.content)
        return r.json()
    def test_auth_cms_seo_inquiry_lifecycle(self):
        admin=Client(enforce_csrf_checks=True)
        public=Client(enforce_csrf_checks=True)
        self.assertEqual(public.get("/api/v1/admin/entries/").status_code,401)
        invalid=self.json_call(admin,"post","/api/v1/auth/login/",{"email":self.admin.email,"password":PASSWORD},False)
        self.assertEqual(invalid.status_code,403)
        session=self.login(admin,self.admin.email)
        self.assertIn("content.publish",session["permissions"])
        self.assertIn("accounts.manage",session["permissions"])
        self.assertEqual(admin.get("/api/v1/auth/session/").json()["email"],self.admin.email)
        page=self.entry(admin,"Pages","Welcome","أهلاً",{"path":"","sections":[]})
        endpoint="/api/v1/content/?module=Pages&path="
        self.assertEqual(public.get(endpoint).json()["count"],0)
        live=self.publish(admin,page)
        self.assertEqual(public.get(endpoint).json()["results"][0]["en"],"Welcome")
        stale=self.json_call(admin,"post",f"/api/v1/admin/entries/{page['id']}/publish/",{"version":page["version"]})
        self.assertEqual(stale.status_code,409)
        updated=self.json_call(admin,"patch",f"/api/v1/admin/entries/{page['id']}/",{"en":"Unapproved change"})
        self.assertEqual(updated.status_code,200)
        self.assertEqual(public.get(endpoint).json()["results"][0]["en"],"Welcome")
        manifest=public.get("/api/v1/seo/manifest/").json()
        self.assertEqual(manifest["pages"][0]["languages"]["en"]["title"],"Welcome")
        revised=self.publish(admin,updated.json())
        self.assertEqual(public.get(endpoint).json()["results"][0]["en"],"Unapproved change")
        viewer=Client(enforce_csrf_checks=True)
        self.login(viewer,self.viewer.email)
        self.assertEqual(viewer.get("/api/v1/admin/entries/").status_code,200)
        self.assertEqual(viewer.get("/api/v1/admin/entries/?module=Users").status_code,403)
        self.assertEqual(viewer.get("/api/v1/admin/inquiries/").status_code,403)
        self.csrf(public)
        r=self.json_call(public,"post","/api/v1/inquiries/",{"name":"Sample Company","email":"sample@example.test","topic":"trade","language":"en","message":"This is a test-only request."})
        self.assertEqual(r.status_code,201,r.content)
        self.assertEqual(set(r.json()),{"id"})
        self.assertEqual(public.get("/api/v1/inquiries/").status_code,405)
        data=admin.get("/api/v1/admin/inquiries/").json()
        self.assertEqual(data["count"],1)
        self.assertEqual(admin.get("/api/v1/admin/inquiries/")["Cache-Control"],"private, no-store")
        self.assertEqual(self.json_call(admin,"post","/api/v1/auth/logout/",{}).status_code,204)
        self.assertEqual(admin.get("/api/v1/auth/session/").status_code,401)
    def test_upload_draft_private_then_public(self):
        admin=Client(enforce_csrf_checks=True)
        anon=Client()
        self.login(admin,self.admin.email)
        b=io.BytesIO()
        Image.new("RGB",(32,32),(20,110,120)).save(b,"PNG")
        upload=SimpleUploadedFile("sample.png",b.getvalue(),content_type="image/png")
        result=admin.post("/api/v1/admin/uploads/",{"file":upload,"en":"Sample product","ar":"منتج تجريبي"},HTTP_X_CSRFTOKEN=admin.cookies["csrftoken"].value)
        self.assertEqual(result.status_code,201,result.content)
        media=result.json()
        path=media["asset"]
        self.assertEqual(anon.get(path).status_code,404)
        draft=admin.get(path)
        self.assertEqual(draft.status_code,200)
        if draft.streaming: b"".join(draft.streaming_content)
        self.publish(admin,media)
        published=anon.get(path)
        self.assertEqual(published.status_code,200)
        self.assertEqual(published["Content-Type"],"image/png")
        if published.streaming: b"".join(published.streaming_content)
        fields=anon.get("/api/v1/content/?module=Media").json()["results"][0]["fields"]
        self.assertNotIn("storageKey",fields)
        self.assertNotIn("checksum",fields)
    def test_public_cache_hit_query_budget(self):
        admin=Client(enforce_csrf_checks=True); self.login(admin,self.admin.email)
        page=self.entry(admin,"Pages","Story","القصة",{"path":"story"})
        self.publish(admin,page)
        anon=Client()
        url="/api/v1/content/?module=Pages&path=story"
        first=anon.get(url)
        self.assertEqual(first.status_code,200)
        with CaptureQueriesContext(connection) as q:
            second=anon.get(url)
        self.assertEqual(second.json(),first.json())
        self.assertLessEqual(len(q),2,[x["sql"] for x in q])
        self.assertEqual(anon.get(url,HTTP_IF_NONE_MATCH=first["ETag"]).status_code,304)
