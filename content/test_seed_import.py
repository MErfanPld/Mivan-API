import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from PIL import Image

from content.models import Entry, PublishedEntry
from content.services import create_entry, publish_entry, update_entry
from content.management.commands.import_mivan_seed import entry_id, DEFAULT_FIXTURE


class SeedImportTests(TransactionTestCase):
    def command(self, *args, **kwargs):
        return call_command("import_mivan_seed", *args, stdout=io.StringIO(), **kwargs)

    def test_complete_four_locale_seed_draft_and_no_overwrite(self):
        self.command(dry_run=True)
        self.assertEqual(Entry.objects.count(),0)
        self.command()
        self.assertEqual(Entry.objects.filter(module="Pages").count(),28)
        self.assertEqual(Entry.objects.filter(module="SEO").count(),28)
        self.assertEqual(Entry.objects.exclude(fr="").exclude(ru="").count(),Entry.objects.count())
        self.assertEqual(PublishedEntry.objects.count(),0)
        en="Editor has changed content"
        e=Entry.objects.get(pk=entry_id("Pages:"))
        update_entry(e.pk,{"en":en},actor=None)
        before=list(Entry.objects.order_by("pk").values())
        self.command()
        self.assertEqual(before,list(Entry.objects.order_by("pk").values()))

    def test_preserve_other_existing_id_by_natural_key(self):
        old=create_entry({"module":"Pages","en":"Existing home","ar":"صفحة","fr":"Accueil","ru":"Главная","fields":{"path":"","sections":[]},"asset":""},entry_id=uuid4())
        before=Entry.objects.get(pk=old.pk).version
        self.command()
        self.assertEqual(Entry.objects.filter(module="Pages",path="").count(),1)
        old.refresh_from_db()
        self.assertEqual(old.version,before)
        self.assertEqual(old.en,"Existing home")
        self.assertGreater(Entry.objects.filter(module="Sections",path="").count(),0)

    def test_backfill_only_missing_matching_never_published(self):
        manifest=json.loads(DEFAULT_FIXTURE.read_text())
        items=[x for x in manifest["entries"] if x["module"]=="Pages" and x["fields"]["path"] in ("","story")]
        with TemporaryDirectory() as d:
            oldfixture=Path(d)/"old.json";newfixture=Path(d)/"new.json"
            oldfixture.write_text(json.dumps({"format":1,"entries":[{k:v for k,v in x.items() if k not in {"fr","ru"}} for x in items]}))
            newfixture.write_text(json.dumps({"format":2,"entries":items}))
            self.command(fixture=oldfixture)
            home=Entry.objects.get(pk=entry_id("Pages:"))
            story=Entry.objects.get(pk=entry_id("Pages:story"))
            publish_entry(story.pk,story.version)
            self.command(fixture=newfixture)
            home.refresh_from_db()
            self.assertEqual(home.fr,"")
            self.command(fixture=newfixture,fill_missing_translations=True)
            home.refresh_from_db();story.refresh_from_db()
            self.assertTrue(home.fr and home.ru)
            self.assertEqual(story.fr,"")
            self.assertEqual(PublishedEntry.objects.get(entry=story).fr,"")
            before=home.version
            self.command(fixture=newfixture,fill_missing_translations=True)
            self.assertEqual(Entry.objects.get(pk=home.pk).version,before)

    def test_verified_asset_dryrun_hash_and_publication(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            assets=root/"public";assets.mkdir()
            media_root=root/"private"
            file=assets/"logo.png"
            Image.new("RGB",(32,32),(173,21,111)).save(file)
            label={"en":"Logo","ar":"شعار","fr":"Logo","ru":"Логотип"}
            source={"path":"/media/logo.png","bytes":file.stat().st_size,"sha256":hashlib.sha256(file.read_bytes()).hexdigest(),**label}
            fixture=root/"fixture.json"
            fixture.write_text(json.dumps({"format":2,"entries":[{"key":"Settings:site","module":"Settings",**label,"fields":{"brand":label,"logo":source["path"]},"asset":""}],"sourceAssets":[source]}))
            with override_settings(PRIVATE_MEDIA_ROOT=media_root,MIVAN_REQUIRE_SCAN=False,PRODUCTION=False):
                self.command(fixture=fixture,asset_root=assets,publish_baseline=True,dry_run=True)
                self.assertEqual(Entry.objects.count(),0)
                self.assertEqual(list(media_root.rglob("*.png")),[])
                data=file.read_bytes()
                file.write_bytes(data[:-1]+bytes([data[-1]^1]))
                with self.assertRaises(CommandError):
                    self.command(fixture=fixture,asset_root=assets,publish_baseline=True)
                self.assertEqual(Entry.objects.count(),0)
                file.write_bytes(data)
                self.command(fixture=fixture,asset_root=assets,publish_baseline=True)
                self.assertEqual(Entry.objects.count(),2)
                self.assertEqual(PublishedEntry.objects.filter(is_live=True).count(),2)
                self.assertTrue(Entry.objects.get(module="Settings").fields["logo"].startswith("/api/v1/media/"))
                before=list(Entry.objects.order_by("pk").values())
                self.command(fixture=fixture,asset_root=assets,publish_baseline=True)
                self.assertEqual(before,list(Entry.objects.order_by("pk").values()))
