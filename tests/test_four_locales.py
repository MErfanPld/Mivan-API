"""Contract coverage for additive four-language CMS, media, SEO, inquiries."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from PIL import Image
from accounts.models import Account, Role
from content.models import Entry, PublishedEntry
from inquiries.models import Inquiry
from content.services import create_entry,publish_entry,project
from content.locales import LOCALES
from content.validation import Invalid,Conflict

L={"en":"Welcome","ar":"أهلاً","fr":"Bienvenue","ru":"Добро пожаловать"}

@override_settings(MIVAN_INQUIRY_RECIPIENTS=[],MIVAN_REQUIRE_SCAN=False,PRODUCTION=False)
class FourLocaleContractTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin=Account.objects.create_user("test-admin@example.test")
        cls.admin.roles.set([Role.objects.get(name="Admin")])
    def setUp(self):
        cache.clear()
        self.c=APIClient();self.c.force_authenticate(self.admin)
        self.public=APIClient()
    def entry(self,module,fields,translations=None,asset=""):
        r=self.c.post("/api/v1/admin/entries/",{"module":module,**(translations or L),"fields":fields,"asset":asset},format="json")
        self.assertEqual(r.status_code,201,r.data)
        return r.data
    def publish(self,p):
        r=self.c.post(f"/api/v1/admin/entries/{p['id']}/publish/",{"version":p["version"]},format="json")
        self.assertEqual(r.status_code,200,r.data)
        return r.data

    def test_four_locale_crud_search_etag_and_draft_isolation(self):
        p=self.entry("Pages",{"path":"","heading":L})
        self.assertEqual({l:p[l] for l in LOCALES},L)
        self.assertEqual(p["fields"]["heading"],L)
        p=self.publish(p)
        for lang,text in L.items():
            r=self.public.get("/api/v1/content/",{"module":"Pages","language":lang,"search":text,"ordering":lang})
            self.assertEqual(r.status_code,200,r.data)
            self.assertEqual(r.data["count"],1)
            self.assertEqual(r.data["results"][0][lang],text)
        url="/api/v1/content/?module=Pages&language=fr"
        before=self.public.get(url);tag=before["ETag"];endpoint=f"/api/v1/admin/entries/{p['id']}/"
        update=self.c.patch(endpoint,{"version":p["version"],"fr":"Texte privé","fields":{"path":"","heading":{"en":"New English","ar":"عربية"}}},format="json")
        self.assertEqual(update.status_code,200,update.data)
        self.assertEqual(update.data["fields"]["heading"]["fr"],"Bienvenue")
        self.assertEqual(update.data["fields"]["heading"]["ru"],"Добро пожаловать")
        self.assertEqual(self.public.get(url,HTTP_IF_NONE_MATCH=tag).status_code,304)
        self.assertEqual(self.public.get("/api/v1/content/",{"search":"Texte privé"}).data["count"],0)
        self.assertEqual(self.c.patch(endpoint,{"version":p["version"],"fr":"Stale"},format="json").status_code,409)
        self.publish(update.data)
        self.assertNotEqual(self.public.get(url)["ETag"],tag)
        self.assertEqual(self.public.get(url).data["results"][0]["fr"],"Texte privé")

    def test_legacy_content_explicit_blank_fallback_and_legacy_patch(self):
        p=self.entry("Pages",{"path":"legacy","heading":{"en":"Old","ar":"قديم"}},{"en":"Old","ar":"قديم"})
        self.assertEqual(p["fr"],"");self.assertEqual(p["ru"],"")
        self.assertEqual(p["fields"]["heading"],{"en":"Old","ar":"قديم","fr":"","ru":""})
        page=Entry.objects.get(pk=p["id"])
        self.assertEqual(page.fields["heading"],{"en":"Old","ar":"قديم"})
        p=self.publish(p)
        self.assertEqual(self.public.get("/api/v1/content/?language=ru").data["results"][0]["ru"],"")
        self.assertEqual(self.public.get("/api/v1/content/?language=fa").status_code,400)
        for lang in ("fr","ru"):
            self.assertEqual(self.c.post("/api/v1/admin/entries/",{"module":"Pages",**L,"fields":{"path":lang+"/invalid"},"asset":""},format="json").status_code,400)
        for bad in ({"heading":{**L,"fr":"<script>alert(1)</script>"}},{"heading":{**L,"de":"Deutsch"}},{"heading":{"en":"E","ru":"R"}}):
            self.assertEqual(self.c.post("/api/v1/admin/entries/",{"module":"Pages",**L,"fields":{"path":"bad",**bad},"asset":""},format="json").status_code,400)
        self.assertEqual(self.c.patch(f"/api/v1/admin/entries/{p['id']}/",{"ru":"<img src=x>"},format="json").status_code,400)

    def test_settings_video_article_nested_four_locale(self):
        labels={l:{"menu":L[l]} for l in LOCALES}
        s=self.entry("Settings",{"brand":L,"labels":labels})
        self.assertEqual(s["fields"]["labels"],labels)
        patch=self.c.patch(f"/api/v1/admin/entries/{s['id']}/",{"fields":{"brand":{"en":"Brand","ar":"علامة"},"labels":{"en":{"menu":"Menu"},"ar":{"menu":"قائمة"}}}},format="json")
        self.assertEqual(patch.status_code,200,patch.data)
        self.assertEqual(patch.data["fields"]["labels"]["ru"]["menu"],L["ru"])
        self.assertEqual(patch.data["fields"]["brand"]["fr"],L["fr"])
        video=self.entry("Videos",{l:[L[l],L[l],L[l]] for l in LOCALES})
        self.assertEqual(video["fields"]["ru"],[L["ru"]]*3)
        translated={l:{"topic":L[l],"title":L[l],"intro":L[l],"sections":[[L[l],L[l]]]} for l in LOCALES}
        article=self.entry("Articles",{"slug":"story","publicationDate":"2026-01-01",**translated})
        self.assertEqual(article["fields"]["fr"],translated["fr"])
        self.publish(article)
        old=self.entry("Articles",{"slug":"legacy-article","publicationDate":"2026-01-01","en":translated["en"],"ar":translated["ar"]},{"en":"Old article","ar":"قديم"})
        self.assertEqual(old["fields"]["fr"],{"topic":"","title":"","intro":"","sections":[]})

    @override_settings(SITE_URL="https://mivan.example.test")
    def test_four_locale_seo_only_real_translation_indexable(self):
        h=self.publish(self.entry("Pages",{"path":"","heading":L}))
        s=self.publish(self.entry("SEO",{"path":"","title":L,"description":L}))
        self.publish(self.entry("Pages",{"path":"legacy"},{"en":"Legacy","ar":"قديم"}))
        rows={p["path"]:p for p in self.public.get("/api/v1/seo/manifest/").json()["pages"]}
        self.assertEqual(set(rows[""]["languages"]),set(LOCALES))
        self.assertEqual(set(rows[""]["alternates"]),set(LOCALES)|{"x-default"})
        for l in LOCALES:
            self.assertTrue(rows[""]["languages"][l]["indexable"])
            self.assertEqual(rows[""]["languages"][l]["title"],L[l])
        self.assertFalse(rows["legacy"]["languages"]["fr"]["indexable"])
        self.assertEqual(rows["legacy"]["languages"]["fr"]["fallbackLanguage"],"en")
        self.assertEqual(rows["legacy"]["languages"]["fr"]["canonical"],"https://mivan.example.test/en/legacy/")
        xml=ET.fromstring(self.public.get("/api/v1/seo/sitemap.xml").content)
        ns={"s":"http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs={node.text for node in xml.findall("s:url/s:loc",ns)}
        self.assertIn("https://mivan.example.test/fr/",locs)
        self.assertIn("https://mivan.example.test/ru/",locs)
        self.assertNotIn("https://mivan.example.test/fr/legacy/",locs)

    def test_media_four_locale_and_inquiry_csrf(self):
        with TemporaryDirectory() as root,override_settings(PRIVATE_MEDIA_ROOT=Path(root)):
            b=BytesIO();Image.new("RGB",(4,4)).save(b,"PNG")
            r=self.c.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile("test.png",b.getvalue(),content_type="image/png"),**L},format="multipart")
            self.assertEqual(r.status_code,201,r.data)
            self.assertEqual(r.data["fields"]["alt"],L)
            self.assertEqual(self.public.get(r.data["asset"]).status_code,404)
            self.publish(r.data)
            r=self.public.get(r.data["asset"])
            self.assertEqual(r.status_code,200)
            if r.streaming:b"".join(r.streaming_content)
        csrf=APIClient(enforce_csrf_checks=True)
        for lang in ("fr","ru"):
            token=csrf.get("/api/v1/auth/csrf/").json()["token"]
            r=csrf.post("/api/v1/inquiries/",{"name":"Sample test","email":"sample@example.test","language":lang,"topic":"trade","message":"Synthetic test inquiry"},format="json",HTTP_X_CSRFTOKEN=token)
            self.assertEqual(r.status_code,201,r.data)
            self.assertEqual(Inquiry.objects.get(pk=r.data["id"]).language,lang)
        self.assertEqual(self.c.get("/api/v1/admin/inquiries/?language=fr").data["count"],1)
        self.assertEqual(self.public.get("/api/v1/admin/inquiries/?language=ru").status_code,401)

    def test_operational_account_names_optional_and_private(self):
        role=self.entry("Roles",{"name":"Custom","permissions":["content.read"]},{"en":"Custom","ar":"خاص","fr":"Personnalisé","ru":"Отдельная роль"})
        self.assertEqual(role["fr"],"Personnalisé")
        user=self.entry("Users",{"email":"new-user@example.test","roles":[role["id"]],"active":True},{"en":"Sample person","ar":"شخص"})
        self.assertEqual((user["fr"],user["ru"]),("",""))
        r=self.c.patch(f"/api/v1/admin/entries/{user['id']}/",{"fr":"Personne","ru":"Пользователь"},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(self.c.get("/api/v1/admin/entries/",{"module":"Users","search":"Пользователь","ordering":"ru"}).data["count"],1)
        self.assertEqual(self.public.get("/api/v1/content/?module=Users").status_code,400)
        self.assertFalse(Account.objects.get(pk=user["id"]).has_usable_password())

    def test_public_read_throttle_ignores_forged_forwarded_headers(self):
        from content.views import PublicContentThrottle
        from unittest.mock import patch
        with patch.object(PublicContentThrottle,"get_rate",return_value="2/min"):
            self.assertEqual(self.public.get("/api/v1/content/",REMOTE_ADDR="192.0.2.1",HTTP_X_FORWARDED_FOR="192.0.2.2").status_code,200)
            self.assertEqual(self.public.get("/api/v1/content/",REMOTE_ADDR="192.0.2.1",HTTP_X_FORWARDED_FOR="192.0.2.3").status_code,200)
            self.assertEqual(self.public.get("/api/v1/content/",REMOTE_ADDR="192.0.2.1",HTTP_X_FORWARDED_FOR="192.0.2.4").status_code,429)
            self.assertEqual(self.public.get("/api/v1/content/",REMOTE_ADDR="192.0.2.5").status_code,200)
