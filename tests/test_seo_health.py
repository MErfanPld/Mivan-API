from xml.etree import ElementTree as ET
from django.test import TestCase, override_settings
from django.core.cache import cache
from django.urls import resolve
from content.models import Entry,PublishedEntry,ContentGeneration
from django.db.models import F

@override_settings(SITE_URL="https://mivan.example.test")
class SEOHealthTests(TestCase):
    def setUp(self):
        cache.clear()
        ContentGeneration.objects.get_or_create(pk=1,defaults={"version":1})
    def add(self,module,path,fields=None,live=True):
        fields={"path":path,**(fields or {})}
        e=Entry.objects.create(module=module,en="English "+path,ar="عربي "+path,
            fields=fields,path=path,version=1)
        if live:
            PublishedEntry.objects.create(entry=e,module=module,en=e.en,ar=e.ar,fields=fields,path=path,version=1,is_live=True)
        return e
    def advance(self):
        ContentGeneration.objects.filter(pk=1).update(version=F("version")+1)
    def test_health(self):
        self.assertEqual(self.client.get("/healthz/").json(),{"status":"ok"})
    def test_manifest_bilingual_draft_protected(self):
        self.add("Pages","")
        self.add("Pages","story")
        self.add("Pages","draft-only",live=False)
        self.add("Pages","trade/thank-you")
        self.add("SEO","story",{"description":{"en":"Story intro","ar":"مقدمة"},"indexable":True})
        data=self.client.get("/api/v1/seo/manifest/").json()
        rows={p["path"]:p for p in data["pages"]}
        self.assertEqual(set(rows),{"","story","trade/thank-you"})
        self.assertEqual(rows[""]["languages"]["en"]["canonical"],"https://mivan.example.test/en/")
        self.assertEqual(rows["story"]["languages"]["ar"]["description"],"مقدمة")
        self.assertFalse(rows["trade/thank-you"]["indexable"])
        self.assertEqual(rows["story"]["alternates"]["x-default"],"https://mivan.example.test/en/story/")
    def test_sitemap_hreflang_no_drafts(self):
        self.add("Pages","")
        self.add("Pages","story")
        self.add("Pages","private",live=False)
        self.add("Pages","trade/thank-you")
        self.add("Pages","alias")
        self.add("SEO","alias",{"canonicalPath":"story"})
        response=self.client.get("/api/v1/seo/sitemap.xml")
        root=ET.fromstring(response.content)
        ns={"s":"http://www.sitemaps.org/schemas/sitemap/0.9","x":"http://www.w3.org/1999/xhtml"}
        urls=root.findall("s:url",ns)
        self.assertEqual(len(urls),4)
        locs=[u.find("s:loc",ns).text for u in urls]
        self.assertNotIn("https://mivan.example.test/en/private/",locs)
        self.assertNotIn("https://mivan.example.test/en/trade/thank-you/",locs)
        self.assertNotIn("https://mivan.example.test/en/alias/",locs)
        for u in urls:
            self.assertEqual({a.attrib["hreflang"] for a in u.findall("x:link",ns)},{"en","ar","x-default"})
    def test_etag_and_generation(self):
        self.add("Pages","")
        url="/api/v1/seo/manifest/"
        first=self.client.get(url)
        self.assertEqual(self.client.get(url,HTTP_IF_NONE_MATCH=first["ETag"]).status_code,304)
        self.add("Pages","story")
        self.advance()
        second=self.client.get(url,HTTP_IF_NONE_MATCH=first["ETag"])
        self.assertEqual(second.status_code,200)
        self.assertNotEqual(second["ETag"],first["ETag"])
        self.assertEqual(len(second.json()["pages"]),2)
    def test_robots_and_openapi(self):
        self.assertIn(b"Disallow: /",self.client.get("/robots.txt").content)
        self.assertIn(b"Disallow: /",self.client.get("/api/v1/seo/robots.txt").content)
        self.add("Pages","")
        self.advance()
        self.assertIn(b"https://mivan.example.test/sitemap.xml",self.client.get("/api/v1/seo/robots.txt").content)
        resp=self.client.get("/api/v1/schema/")
        self.assertEqual(resp.status_code,200)
        self.assertIn("application/json",resp["Content-Type"])
        content=b"".join(resp.streaming_content)
        import json
        self.assertIn("/content/",json.loads(content)["paths"])
