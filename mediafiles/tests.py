import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase, override_settings
from PIL import Image, PngImagePlugin
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError
from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, TextStringObject
from accounts.models import Role
from content.models import Entry, PublishedEntry
from .models import SecureMedia
from .storage import private_storage
from .validation import malware_scan, ScanUnavailable, UnsafeMedia


def raster(fmt="PNG"):
    target = io.BytesIO()
    img = Image.new("RGB", (20, 12), (78, 123, 210))
    kwargs = {}
    if fmt == "PNG":
        meta = PngImagePlugin.PngInfo()
        meta.add_text("test", "MIVAN_PRIVATE_TEST_METADATA")
        kwargs["pnginfo"] = meta
    img.save(target, format=fmt, **kwargs)
    return target.getvalue()


def sample_pdf(active=False):
    target = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(150, 100)
    if active:
        # Metadata only: assert that active PDF action dictionaries are rejected.
        writer.root_object.update({NameObject("/OpenAction"): DictionaryObject({
            NameObject("/S"): NameObject("/JavaScript"),
            NameObject("/JS"): TextStringObject("test"),
        })})
    writer.write(target)
    return target.getvalue()


@override_settings(MIVAN_REQUIRE_SCAN=False, MIVAN_CLAMAV_COMMAND="")
class MediaAPITests(TestCase):
    endpoint = "/api/v1/admin/uploads/"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        upload_role = Role.objects.create(name="Upload specialist", name_ar="رفع", permissions=["media.upload"])
        read_role = Role.objects.create(name="Read specialist", name_ar="قراءة", permissions=["content.read"])
        cls.uploader = User.objects.create_user(email="uploader@example.test")
        cls.uploader.roles.set([upload_role])
        cls.reader = User.objects.create_user(email="reader@example.test")
        cls.reader.roles.set([read_role])
        cls.other = User.objects.create_user(email="other@example.test")
        cls.other.roles.clear()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(PRIVATE_MEDIA_ROOT=Path(self.temp.name))
        self.override.enable()
        self.addCleanup(self.override.disable)
        cache.clear()
        self.uploader_client = APIClient()
        self.uploader_client.force_authenticate(self.uploader)
        self.client = APIClient()

    def upload(self, name="test.png", content=None, mime="image/png", client=None):
        data = {"file":SimpleUploadedFile(name, raster() if content is None else content, content_type=mime), "en":"Sample alternative", "ar":"وصف تجريبي"}
        return (client or self.uploader_client).post(self.endpoint, data, format="multipart")

    def mark_published(self, entry):
        # Content publication service is tested by the content app; isolate the
        # download gate to prove it uses the live, exact publication snapshot.
        return PublishedEntry.objects.create(
            entry=entry, module="Media", en=entry.en, ar=entry.ar,
            fields={}, asset=entry.asset, version=entry.version, is_live=True,
        )

    def test_image_reencoded_and_draft_gated_until_live(self):
        result = self.upload()
        self.assertEqual(result.status_code, 201, result.data)
        data = result.data
        self.assertEqual(data["module"], "Media")
        self.assertEqual(data["status"], "draft")
        entry = Entry.objects.get(pk=data["id"])
        media = SecureMedia.objects.get(entry=entry)
        self.assertEqual(entry.asset, f"/api/v1/media/{media.pk}/")
        self.assertEqual((media.width, media.height), (20, 12))
        self.assertRegex(media.storage_key, r"^uploads/[a-f0-9]{32}\.png$")
        with private_storage().open(media.storage_key, "rb") as f:
            saved = f.read()
        self.assertNotIn(b"MIVAN_PRIVATE_TEST_METADATA", saved)
        self.assertEqual(self.client.get(entry.asset).status_code, 404)
        c = APIClient()
        c.force_authenticate(self.other)
        self.assertEqual(c.get(entry.asset).status_code, 404)
        c.force_authenticate(self.reader)
        response = c.get(entry.asset)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), saved)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        wrong = self.mark_published(entry)
        wrong.asset = "/media/not-this-file.png"
        wrong.save(update_fields=["asset"])
        self.assertEqual(self.client.get(entry.asset).status_code, 404)
        wrong.asset = entry.asset
        wrong.save(update_fields=["asset"])
        public = self.client.get(entry.asset, HTTP_RANGE="bytes=0-9")
        self.assertEqual(public.status_code, 206)
        self.assertEqual(public["Content-Range"], f"bytes 0-9/{len(saved)}")
        self.assertEqual(b"".join(public.streaming_content), saved[:10])
        self.assertEqual(self.client.get(entry.asset, HTTP_RANGE="bytes=1000000-").status_code, 416)
        self.assertEqual(self.client.get(entry.asset, HTTP_RANGE="bytes=0-1,2-3").status_code, 416)
        wrong.is_live = False
        wrong.save(update_fields=["is_live"])
        self.assertEqual(self.client.get(entry.asset).status_code, 404)

    def test_unauthorized_upload_and_invalid_formats(self):
        self.assertIn(self.upload(client=self.client).status_code, (401, 403))
        reader = APIClient()
        reader.force_authenticate(self.reader)
        self.assertEqual(self.upload(client=reader).status_code, 403)
        for name, mime, body in [
            ("danger.svg","image/svg+xml",b"<svg><script>1</script></svg>"),
            ("fake.png","image/png",b"<html>not an image</html>"),
            ("wrong.jpg","image/jpeg",raster()),
            ("wrong.png","image/jpeg",raster()),
            ("test.tiff","image/tiff",raster("TIFF")),
            ("tiff-disguised.png","image/png",raster("TIFF")),
            ("test.mp4","video/mp4",b"not a movie container"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(self.upload(name, body, mime).status_code, 415)
        self.assertEqual(SecureMedia.objects.count(), 0)
        self.assertEqual(list(Path(self.temp.name).glob("uploads/*")), [])

    def test_pdf_active_content_denied_and_valid_pdf_downloaded(self):
        rejected = self.upload("active.pdf", sample_pdf(True), "application/pdf")
        self.assertEqual(rejected.status_code, 400)
        okay = self.upload("document.pdf", sample_pdf(), "application/pdf")
        self.assertEqual(okay.status_code, 201, okay.data)
        response = self.uploader_client.get(okay.data["asset"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        b"".join(response.streaming_content)

    def test_too_large_and_cleanup_on_failed_entry_creation(self):
        oversize = self.upload("big.png", b"0"*(10*1024*1024+1), "image/png")
        self.assertEqual(oversize.status_code, 413)
        with patch("mediafiles.views.create_entry", side_effect=ValidationError("test rejection")):
            self.assertEqual(self.upload().status_code, 400)
        self.assertEqual(SecureMedia.objects.count(), 0)
        self.assertEqual(list(Path(self.temp.name).glob("uploads/*")), [])

    def test_high_capacity_public_media_and_conditional_authorization(self):
        from content.services import publish_entry, unpublish_entry
        result=self.upload()
        self.assertEqual(result.status_code,201,result.data)
        entry=Entry.objects.get(pk=result.data["id"])
        # Private preview never sends ETag or responds 304.
        draft=self.uploader_client.get(entry.asset,HTTP_IF_NONE_MATCH="*")
        self.assertEqual(draft.status_code,200)
        self.assertIn("no-store",draft["Cache-Control"])
        self.assertNotIn("ETag",draft)
        b"".join(draft.streaming_content)
        live=publish_entry(entry.pk,entry.version)
        first=self.client.get(entry.asset)
        self.assertEqual(first.status_code,200)
        body=b"".join(first.streaming_content)
        etag=first["ETag"]
        self.assertIn("must-revalidate",first["Cache-Control"])
        self.assertIn("max-age=0",first["Cache-Control"])
        # More than the previous default anonymous read limit on one source.
        for _ in range(150):
            cached=self.client.get(entry.asset,HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(cached.status_code,304)
            self.assertEqual(cached["ETag"],etag)
            self.assertIn("must-revalidate",cached["Cache-Control"])
        partial=self.client.get(entry.asset,HTTP_RANGE="bytes=0-9",HTTP_IF_RANGE=etag)
        self.assertEqual(partial.status_code,206)
        self.assertEqual(b"".join(partial.streaming_content),body[:10])
        self.assertEqual(partial["ETag"],etag)
        stale_range=self.client.get(entry.asset,HTTP_RANGE="bytes=0-9",HTTP_IF_RANGE='"stale"')
        self.assertEqual(stale_range.status_code,200)
        self.assertEqual(b"".join(stale_range.streaming_content),body)
        self.assertEqual(self.client.head(entry.asset)["Content-Length"],str(len(body)))
        invalid=self.client.get(entry.asset,HTTP_RANGE="bytes=999999-")
        self.assertEqual(invalid.status_code,416)
        self.assertIn("no-store",invalid["Cache-Control"])
        self.assertNotIn("ETag",invalid)
        unpublish_entry(live.pk,live.version)
        denied=self.client.get(entry.asset,HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(denied.status_code,404)
        self.assertIn("no-store",denied["Cache-Control"])
        self.assertNotIn("ETag",denied)
        still_private=self.uploader_client.get(entry.asset,HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(still_private.status_code,200)
        self.assertIn("no-store",still_private["Cache-Control"])
        self.assertNotIn("ETag",still_private)
        b"".join(still_private.streaming_content)

    def test_media_read_throttle_ignores_forged_forwarded_for(self):
        from .views import MediaReadThrottle
        result=self.upload()
        entry=Entry.objects.get(pk=result.data["id"])
        self.mark_published(entry)
        with patch.object(MediaReadThrottle,"get_rate",return_value="2/min"):
            for forwarded in ("192.0.2.2","192.0.2.3"):
                r=self.client.get(entry.asset,REMOTE_ADDR="192.0.2.1",HTTP_X_FORWARDED_FOR=forwarded)
                self.assertEqual(r.status_code,200)
                b"".join(r.streaming_content)
            denied=self.client.get(entry.asset,REMOTE_ADDR="192.0.2.1",HTTP_X_FORWARDED_FOR="192.0.2.4")
            self.assertEqual(denied.status_code,429)
            self.assertIn("no-store",denied["Cache-Control"])
            allowed=self.client.get(entry.asset,REMOTE_ADDR="192.0.2.5")
            self.assertEqual(allowed.status_code,200)
            b"".join(allowed.streaming_content)

    def test_require_scan_rejects_unscanned_drafts_and_public_files(self):
        result = self.upload()
        self.assertEqual(result.status_code, 201, result.data)
        self.mark_published(Entry.objects.get(pk=result.data["id"]))
        with override_settings(MIVAN_REQUIRE_SCAN=True, MIVAN_CLAMAV_COMMAND=""):
            self.assertEqual(self.client.get(result.data["asset"]).status_code, 404)
            self.assertEqual(self.uploader_client.get(result.data["asset"]).status_code, 404)
            self.assertEqual(self.upload().status_code, 503)

    def test_actual_content_publish_and_unpublish(self):
        from content.services import publish_entry, unpublish_entry
        result = self.upload()
        self.assertEqual(result.status_code, 201, result.data)
        entry = Entry.objects.get(pk=result.data["id"])
        publisher = get_user_model().objects.create_user(email="publisher@example.test")
        role = Role.objects.create(name="Publisher for media integration", name_ar="نشر", permissions=["content.publish"])
        publisher.roles.set([role])
        live = publish_entry(entry.pk, entry.version, actor=publisher)
        self.assertEqual(live.status, "published")
        served = self.client.get(entry.asset)
        self.assertEqual(served.status_code, 200)
        b"".join(served.streaming_content)
        unpublish_entry(live.pk, live.version, actor=publisher)
        self.assertEqual(self.client.get(entry.asset).status_code, 404)

    @override_settings(PRODUCTION=True, MIVAN_REQUIRE_SCAN=False, MIVAN_CLAMAV_COMMAND="")
    def test_production_cannot_disable_scanner_at_upload(self):
        self.assertEqual(self.upload().status_code, 503)

    def test_valid_mp4(self):
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            self.skipTest("ffmpeg and ffprobe needed for MP4 integration test")
        path = Path(self.temp.name)/"test.mp4"
        built = subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=10",
            "-t", "1", "-an", "-c:v", "mpeg4", "-movflags", "+faststart", str(path),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        self.assertEqual(built.returncode, 0)
        result = self.upload("test.mp4", path.read_bytes(), "video/mp4")
        self.assertEqual(result.status_code, 201, result.data)
        item = SecureMedia.objects.get(entry_id=result.data["id"])
        self.assertEqual((item.width, item.height), (64, 64))
        self.assertGreater(item.duration, 0)


class ScannerTests(SimpleTestCase):
    @override_settings(MIVAN_REQUIRE_SCAN=True, MIVAN_CLAMAV_COMMAND='clamdscan --fdpass --no-summary')
    def test_scanner_no_shell_fail_closed(self):
        path = Path("/tmp/fake")
        with patch("mediafiles.validation.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(malware_scan(path))
            args = run.call_args.args[0]
            self.assertEqual(args, ["clamdscan", "--fdpass", "--no-summary", str(path)])
            self.assertFalse(run.call_args.kwargs.get("shell", False))
            run.return_value.returncode = 1
            with self.assertRaises(UnsafeMedia):
                malware_scan(path)
            run.return_value.returncode = 2
            with self.assertRaises(ScanUnavailable):
                malware_scan(path)
            run.side_effect = subprocess.TimeoutExpired("scanner", 120)
            with self.assertRaises(ScanUnavailable):
                malware_scan(path)
