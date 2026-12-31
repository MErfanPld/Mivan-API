import hashlib
import tempfile
import uuid
from pathlib import Path
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from accounts.models import Account, Role
from .models import Entry, EntryReference, PublishedEntry
from .services import create_entry, update_entry, publish_entry, unpublish_entry, delete_entry, project, public_generation
from .validation import Invalid,Conflict


def data(module,fields,en="English",ar="العربية",asset=""):
    return {"module":module,"en":en,"ar":ar,"fields":fields,"asset":asset}


class EditorialServicesTests(TestCase):
    def setUp(self):cache.clear()
    def test_published_snapshot_version_and_cache_generation(self):
        page=create_entry(data("Pages",{"path":""},en="Home"))
        self.assertEqual(page.status,"draft")
        generation=public_generation()
        page=publish_entry(page.pk,page.version)
        snapshot=PublishedEntry.objects.get(entry=page,is_live=True)
        self.assertEqual(snapshot.en,"Home")
        self.assertEqual(page.version,2)
        self.assertGreater(public_generation(),generation)
        generation=public_generation()
        page=update_entry(page.pk,{"en":"Edited draft"})
        self.assertEqual(page.status,"draft")
        self.assertEqual(PublishedEntry.objects.get(entry=page,is_live=True).en,"Home")
        self.assertEqual(public_generation(),generation)
        with self.assertRaises(Conflict):publish_entry(page.pk,2)
        page=publish_entry(page.pk,page.version)
        self.assertEqual(PublishedEntry.objects.get(entry=page,is_live=True).en,"Edited draft")
        self.assertEqual(PublishedEntry.objects.filter(entry=page).count(),2)
        with self.assertRaises(Conflict):delete_entry(page.pk)
        page=unpublish_entry(page.pk,page.version)
        self.assertFalse(PublishedEntry.objects.filter(entry=page,is_live=True).exists())
        self.assertEqual(PublishedEntry.objects.filter(entry=page).count(),2)
        delete_entry(page.pk)
        self.assertFalse(Entry.objects.filter(pk=page.pk).exists())

    def test_identity_validation_and_protected_refs(self):
        category=create_entry(data("Categories",{"slug":"malt"}))
        localized={"en":"Description","ar":"وصف"}
        product=create_entry(data("Products",{"slug":"original","group":"malt","n":localized,"desc":localized,"sub":localized,"pack":localized,"color":"#123abc"}))
        self.assertEqual(product.fields["group"],str(category.pk))
        self.assertEqual(product.group,"malt")
        with self.assertRaises(Conflict):delete_entry(category.pk)
        with self.assertRaises(Conflict):publish_entry(product.pk,product.version)
        category=publish_entry(category.pk,category.version)
        product=publish_entry(product.pk,product.version)
        with self.assertRaises(Conflict):unpublish_entry(category.pk,category.version)
        with self.assertRaises(Conflict):update_entry(category.pk,{"fields":{"slug":"other"}})
        with self.assertRaises(Conflict):create_entry(data("Products",{"slug":"original","group":"malt"}))
        product=unpublish_entry(product.pk,product.version)
        delete_entry(product.pk)
        category=unpublish_entry(category.pk,category.version)
        delete_entry(category.pk)

    def test_structural_parent_and_self_cta_allow_safe_publication_order(self):
        home=create_entry(data("Pages",{"path":""}))
        section=create_entry(data("Sections",{"path":"","position":1,"blockType":"body","ctaPath":""}))
        # Owner is a structural backlink; own CTA can be part of the future page.
        section=publish_entry(section.pk,section.version)
        home=update_entry(home.pk,{"fields":{"path":"","sections":[str(section.pk)]}})
        home=publish_entry(home.pk,home.version)
        with self.assertRaises(Conflict):unpublish_entry(section.pk,section.version)
        home=unpublish_entry(home.pk,home.version)
        section=unpublish_entry(section.pk,section.version)
        with self.assertRaises(Conflict):delete_entry(home.pk)
        with self.assertRaises(Conflict):delete_entry(section.pk)

    def test_menus_wrong_module_cycles_and_live_graph(self):
        root=create_entry(data("Menus",{"location":"header","links":[]}))
        child=create_entry(data("Menus",{"location":"header","parent":str(root.pk),"links":[]}))
        with self.assertRaises(Invalid):update_entry(root.pk,{"fields":{"location":"header","links":[],"parent":str(child.pk)}})
        root=publish_entry(root.pk,root.version)
        child=publish_entry(child.pk,child.version)
        child=update_entry(child.pk,{"fields":{"location":"header","links":[]}})
        root=update_entry(root.pk,{"fields":{"location":"header","links":[],"parent":str(child.pk)}})
        # Mutable graph is now acyclic but live child points at this root.
        with self.assertRaises(Conflict):publish_entry(root.pk,root.version)

    def test_unsafe_and_private_fields_rejected(self):
        for bad in ["../secret","https://bad.invalid/","//bad.invalid/","a/%2e%2e/b","a?key=x","/api/v1/auth","dashboard"]:
            with self.subTest(path=bad),self.assertRaises(Invalid):
                create_entry(data("Pages",{"path":bad}))
        for label in ["<img src=x onerror=alert(1)>","&lt;script&gt;evil&lt;/script&gt;", "javascript:alert(1)"]:
            with self.subTest(label=label),self.assertRaises(Invalid):
                create_entry(data("Pages",{"path":"unsafe"},en=label))
        with self.assertRaises(Invalid):create_entry(data("Settings",{"apiKey":"secret"}))
        with self.assertRaises(Invalid):create_entry(data("Users",{}))
        with self.assertRaises(Invalid):create_entry(data("Pages",{"path":"bad","heading":{"en":"E","fr":"F"}}))
        with self.assertRaises(Invalid):create_entry(data("Pages",{"path":"bad"},asset="/media/../secret"))
        with self.assertRaises(Invalid):create_entry(data("Menus",{"location":"header","links":["not-a-page"]}))
        with self.assertRaises(Invalid):create_entry(data("Settings",{"links":[{"type":"website","url":"https://[","approved":True}]}))

    def test_unverified_document_and_legacy_media_not_publishable(self):
        legacy=create_entry(data("Media",{"source":"legacy","alt":{"en":"Media","ar":"صورة"}},asset="/media/old.webp"))
        with self.assertRaises(Conflict):publish_entry(legacy.pk,legacy.version)
        catalog=create_entry(data("Catalogs",{"language":"en","approved":True,"products":[]}))
        with self.assertRaises(Conflict):publish_entry(catalog.pk,catalog.version)
        page=create_entry(data("Pages",{"path":"about"},asset="/media/old.webp"))
        with self.assertRaises(Conflict):publish_entry(page.pk,page.version)

    def test_media_verification_linkage_and_private_metadata(self):
        from mediafiles.models import SecureMedia
        with tempfile.TemporaryDirectory() as temp, override_settings(PRIVATE_MEDIA_ROOT=Path(temp),MIVAN_REQUIRE_SCAN=True):
            mid=uuid.uuid4()
            raw=b"validated test fixture"
            path=f"uploads/{mid.hex}.webp"
            f=Path(temp,path);f.parent.mkdir();f.write_bytes(raw)
            sha=hashlib.sha256(raw).hexdigest()
            asset=f"/api/v1/media/{mid}/"
            m=create_entry(data("Media",{"mediaId":str(mid),"storageKey":path,"mime":"image/webp","bytes":len(raw),"checksum":sha,"alt":{"en":"Media","ar":"صورة"},"derivatives":[]},asset=asset),trusted_media=True)
            SecureMedia.objects.create(id=mid,entry=m,storage_key=path,mime="image/webp",byte_size=len(raw),checksum=sha,scan_verified=True)
            m=publish_entry(m.pk,m.version)
            visible=project(PublishedEntry.objects.get(entry=m,is_live=True))
            self.assertNotIn("storageKey",visible["fields"])
            self.assertNotIn("checksum",visible["fields"])
            p=create_entry(data("Pages",{"path":"media-page"},asset=asset))
            p=publish_entry(p.pk,p.version)
            with self.assertRaises(Conflict):unpublish_entry(m.pk,m.version)
            with self.assertRaises(Invalid):update_entry(m.pk,{"asset":"/media/fake.webp"})


class EntryApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c=APIClient()
        self.editor=Account.objects.create_user(email="editor-content@example.invalid")
        self.editor.roles.set([Role.objects.get(name="Site Manager")])
        self.admin=Account.objects.create_user(email="admin-content@example.invalid")
        self.admin.roles.set([Role.objects.get(name="Super Admin")])

    def test_auth_permissions_and_projection(self):
        base="/api/v1/admin/entries/"
        self.assertEqual(self.c.get(base).status_code,401)
        self.c.force_authenticate(self.editor)
        res=self.c.post(base,data("Pages",{"path":"api-test"}),format="json")
        self.assertEqual(res.status_code,403,res.data)
        self.c.force_authenticate(self.admin)
        res=self.c.post(base,data("Pages",{"path":"api-test"}),format="json")
        self.assertEqual(res.status_code,201,res.data)
        self.c.force_authenticate(self.editor)
        p=res.json();self.assertEqual(p["status"],"draft")
        endpoint=base+p["id"]+"/"
        self.assertEqual(self.c.post(endpoint+"publish/",{"version":1},format="json").status_code,403)
        self.assertEqual(self.c.post(base,data("Settings",{}),format="json").status_code,201)
        self.assertEqual(self.c.post(base,data("Media",{}),format="json").status_code,400)
        self.c.force_authenticate(self.admin)
        self.assertEqual(self.c.patch(endpoint,{"status":"published"},format="json").status_code,400)
        r=self.c.post(endpoint+"publish/",{"version":1},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.json()["status"],"published")
        self.assertEqual(self.c.post(endpoint+"publish/",{"version":1},format="json").status_code,409)
        self.assertEqual(self.c.get(base+"?module=Pages&status=published").json()["count"],1)
        self.assertEqual(self.c.get(base+"?module=Users").status_code,200)

    def test_settings_admin_only_and_staged_section_hidden(self):
        s=create_entry(data("Settings",{}))
        page=create_entry(data("Pages",{"path":"stage"}))
        section=create_entry(data("Sections",{"path":"stage","blockType":"body","position":1}))
        section=publish_entry(section.pk,section.version)
        self.assertEqual(self.c.get("/api/v1/content/?module=Sections").json()["count"],0)
        page=publish_entry(page.pk,page.version)
        self.assertEqual(self.c.get("/api/v1/content/?module=Sections").json()["count"],1)
        employee=Account.objects.create_user(email="employee-content@example.invalid")
        self.c.force_authenticate(employee)
        base="/api/v1/admin/entries/"
        self.assertEqual(self.c.get(base+"?module=Settings").status_code,403)
        self.assertEqual(self.c.get(base+str(s.pk)+"/").status_code,403)
        self.assertNotIn("Settings",[v["module"] for v in self.c.get(base).json()["results"]])
        self.c.force_authenticate(self.admin)
        self.assertEqual(self.c.get(base+"?module=Settings").json()["count"],1)

    def test_public_filters_permissions_and_etag(self):
        page=create_entry(data("Pages",{"path":""},en="Home",ar="الرئيسية"))
        page=publish_entry(page.pk,page.version)
        create_entry(data("Pages",{"path":"draft-only"},en="PRIVATE DRAFT"))
        cat=create_entry(data("Categories",{"slug":"malt"}))
        publish_entry(cat.pk,cat.version)
        self.assertEqual(self.c.get("/api/v1/content/?path=").json()["count"],1)
        self.assertEqual(self.c.get("/api/v1/content/?path=drinks/malt").json()["count"],1)
        url="/api/v1/content/?module=Pages&path=&language=ar"
        r=self.c.get(url)
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.json()["count"],1)
        self.assertEqual(r.json()["results"][0]["ar"],"الرئيسية")
        etag=r["ETag"]
        self.assertEqual(self.c.get(url,HTTP_IF_NONE_MATCH=etag).status_code,304)
        self.assertEqual(self.c.get("/api/v1/content/?search=PRIVATE").json()["count"],0)
        self.assertEqual(self.c.get("/api/v1/content/?search=الرئيسية").json()["count"],1)
        self.assertEqual(self.c.get("/api/v1/content/?module=Users").status_code,400)
        self.assertEqual(self.c.get("/api/v1/content/?page_size=101").status_code,400)
        self.assertEqual(self.c.get("/api/v1/content/?language=de").status_code,400)
        self.assertEqual(self.c.get("/api/v1/content/?search=%00").status_code,400)
        self.assertEqual(self.c.get("/api/v1/content/?page=99").json(),{"count":2,"results":[]})
        page=update_entry(page.pk,{"en":"Unpublished edit"})
        self.assertEqual(self.c.get(url,HTTP_IF_NONE_MATCH=etag).status_code,304)
        page=publish_entry(page.pk,page.version)
        r=self.c.get(url,HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["results"][0]["en"],"Unpublished edit")
        self.assertNotEqual(r["ETag"],etag)
        page=unpublish_entry(page.pk,page.version)
        self.assertEqual(self.c.get(url).json()["count"],0)
