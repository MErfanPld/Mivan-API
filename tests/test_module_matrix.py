"""One real published test record per editorial module, with verified test media."""
import shutil
import subprocess
import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from content.models import PUBLIC_MODULES
from mediafiles.tests import raster, sample_pdf

L={"en":"Sample test", "ar":"نموذج تجريبي"}
@override_settings(MIVAN_REQUIRE_SCAN=False,MIVAN_CLAMAV_COMMAND="")
class ModuleMatrix(TestCase):
    def setUp(self):
        cache.clear()
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        opts=override_settings(PRIVATE_MEDIA_ROOT=self.root)
        opts.enable(); self.addCleanup(opts.disable)
        self.admin=get_user_model().objects.create_superuser("matrix@example.test","QA-Mivan-2026!Strong-Only")
        self.client=APIClient()
        self.client.force_authenticate(self.admin)
        self.anon=APIClient()
        self.endpoint="/api/v1/admin/entries/"
        self.covered=set()
    def publish(self, row):
        r=self.client.post(f"{self.endpoint}{row['id']}/publish/",{"version":row["version"]},format="json")
        self.assertEqual(r.status_code,200,(row["module"],r.data))
        self.covered.add(row["module"])
        return r.data
    def add(self,module,fields,asset=""):
        r=self.client.post(self.endpoint,{"module":module,"en":L["en"],"ar":L["ar"],"fields":fields,"asset":asset},format="json")
        self.assertEqual(r.status_code,201,(module,r.data))
        self.assertEqual(r.data["status"],"draft")
        return self.publish(r.data)
    def media(self,name,kind,data):
        r=self.client.post("/api/v1/admin/uploads/",{"file":SimpleUploadedFile(name,data,content_type=kind),"en":L["en"],"ar":L["ar"]},format="multipart")
        self.assertEqual(r.status_code,201,r.data)
        return self.publish(r.data)
    def test_all_editorial_modules_create_publish_read(self):
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            self.skipTest("ffmpeg/ffprobe required to exercise all modules")
        image=self.media("image.png","image/png",raster())
        pdf=self.media("document.pdf","application/pdf",sample_pdf())
        video_path=self.root/"sample.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=black:s=64x64:r=10","-t","1","-an","-c:v","mpeg4","-movflags","+faststart",str(video_path)],check=True,timeout=15)
        video=self.media("video.mp4","video/mp4",video_path.read_bytes())
        page=self.add("Pages",{"path":"production","sections":[]})
        self.add("Sections",{"path":"production","blockType":"body","position":1,"body":L,"media":image["id"]})
        self.add("Menus",{"location":"header","links":["production"]})
        self.add("Settings",{"brand":L,"logo":image["id"],"contacts":[]})
        self.add("Videos",{"position":1,"destination":"production","heading":L,"cta":L,"desktop":video["id"],"poster":image["id"]},video["asset"])
        self.add("Banners",{"path":"production","position":1,"heading":L,"media":image["id"]},image["asset"])
        self.add("Sliders",{"path":"production","position":1,"heading":L,"media":image["id"]},image["asset"])
        category=self.add("Categories",{"slug":"sample-malt","description":L,"media":[image["id"]]})
        product=self.add("Products",{"slug":"sample-drink","group":category["id"],"n":L,"sub":L,"desc":L,"pack":L,"color":"#d6c7ad","media":[image["id"]]},image["asset"])
        self.add("Flavors",{"product":product["id"],"name":L})
        package=self.add("Packaging",{"product":product["id"],"name":L,"size":100,"unit":"mL","verified":True})
        self.add("Specifications",{"product":product["id"],"pack":package["id"],"ingredients":L,"verified":True,"nutrition":{"servingBasis":{"value":100,"unit":"mL"},"nutrients":[{"name":L,"value":10,"unit":"kcal"}]}})
        self.add("Factory",{"path":"production","body":L,"stages":[{"body":L,"position":1}]})
        self.add("Production",{"path":"production","body":L,"position":1})
        self.add("Certificates",{"issuer":"Test fixture issuer","approved":True,"language":"en","pdf":pdf["id"]})
        self.add("Catalogs",{"language":"ar","approved":True,"products":[product["id"]],"pdf":pdf["id"]})
        self.add("Articles",{"slug":"sample-article","publicationDate":"2026-01-01","image":image["id"],"link":"production","en":{"topic":"Test","title":"Test","intro":"Test","sections":[["Heading","Body"]]},"ar":{"topic":"اختبار","title":"اختبار","intro":"اختبار","sections":[["عنوان","نص"]]}})
        self.add("SEO",{"path":"production","title":L,"description":L,"socialImage":image["id"],"indexable":True})
        group=self.add("CatalogGroups",{"slug":"test-functional","approved":True})
        sub=self.add("CatalogSubgroups",{"slug":"test-vitamin","group":group["id"],"approved":True})
        brand=self.add("CatalogBrands",{"slug":"test-brand","group":group["id"],"subgroup":sub["id"],"approved":True})
        cp=self.add("CatalogProducts",{"slug":"test-only-product","group":group["id"],"subgroup":sub["id"],"brand":brand["id"],"approved":True,"description":L})
        field=self.add("CatalogFields",{"slug":"test-vitamin-amount","unit":"mg","approved":True})
        sku=self.add("CatalogSKUs",{"slug":"test-only-sku","product":cp["id"],"skuCode":"TEST-ONLY-250","volume":250,"servingSize":250,"servingsPerContainer":1,"packaging":L,"ingredients":L,"allergens":L,"warnings":L,"country":L,"approved":True,"nutrition":[{"name":L,"unit":"g","per100":2,"perServing":5}],"specifications":[{"field":field["id"],"value":L}]})
        self.add("CatalogDocuments",{"slug":"test-only-doc","sku":sku["id"],"document":pdf["id"],"access":"public","approved":True})
        self.assertEqual(self.covered,set(PUBLIC_MODULES))
        for module in PUBLIC_MODULES:
            res=self.anon.get("/api/v1/content/",{"module":module,"language":"ar"})
            self.assertEqual(res.status_code,200,(module,res.data))
            self.assertGreaterEqual(res.json()["count"],1,module)
            self.assertTrue(all(x["status"]=="published" and x["en"] and x["ar"] for x in res.json()["results"]))
        manifest=self.anon.get("/api/v1/seo/manifest/").json()
        row=next(p for p in manifest["pages"] if p["path"]=="production")
        self.assertTrue(row["languages"]["en"]["socialImage"].endswith(image["asset"]))
