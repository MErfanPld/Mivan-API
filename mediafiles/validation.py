import hashlib
import json
import math
import re
import shlex
import struct
import subprocess
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path
from django.conf import settings
from rest_framework.exceptions import APIException
from PIL import Image, ImageOps, UnidentifiedImageError


MB = 1024 * 1024
FORMATS = {
    ".jpg": ("image/jpeg", "JPEG", 10*MB, ".jpg"),
    ".jpeg": ("image/jpeg", "JPEG", 10*MB, ".jpg"),
    ".png": ("image/png", "PNG", 10*MB, ".png"),
    ".webp": ("image/webp", "WEBP", 10*MB, ".webp"),
    ".pdf": ("application/pdf", "PDF", 25*MB, ".pdf"),
    ".mp4": ("video/mp4", "MP4", 250*MB, ".mp4"),
}
MAX_PIXELS = 30_000_000


class TooLarge(APIException):
    status_code = 413
    default_detail = "Upload exceeds the allowed size."


class UnsupportedMedia(APIException):
    status_code = 415
    default_detail = "Unsupported or invalid file format."


class UnsafeMedia(APIException):
    status_code = 400
    default_detail = "Upload did not pass security validation."


class ScanUnavailable(APIException):
    status_code = 503
    default_detail = "File verification unavailable. Try again later."


@dataclass(frozen=True)
class VerifiedFile:
    path: Path
    mime: str
    ext: str
    bytes: int
    checksum: str
    scanned: bool
    width: int | None = None
    height: int | None = None
    duration: float | None = None


def generated_key(key):
    return isinstance(key, str) and re.fullmatch(r"uploads/[0-9a-f]{32}\.(jpg|png|webp|pdf|mp4)", key) is not None


def scan_required():
    return getattr(settings, "PRODUCTION", False) or getattr(settings, "MIVAN_REQUIRE_SCAN", False)


def malware_scan(path):
    command = getattr(settings, "MIVAN_CLAMAV_COMMAND", "")
    if not command:
        if scan_required():
            raise ScanUnavailable()
        return False
    try:
        args = shlex.split(command)
        if not args:
            raise ValueError
        result = subprocess.run(
            [*args, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=120, check=False,
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        raise ScanUnavailable() from None
    if result.returncode == 1:
        raise UnsafeMedia()
    if result.returncode != 0:
        raise ScanUnavailable()
    return True


def reencode_image(raw, final, kind):
    try:
        with raw.open("rb") as source:
            magic = source.read(12)
        signature_ok = {
            "JPEG": magic.startswith(b"\xff\xd8\xff"),
            "PNG": magic.startswith(b"\x89PNG\r\n\x1a\n"),
            "WEBP": magic.startswith(b"RIFF") and magic[8:12] == b"WEBP",
        }.get(kind, False)
        if not signature_ok:
            raise UnsupportedMedia()
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(raw, formats=[kind]) as image:
                if image.format != kind or max(image.width, image.height) > 12000 or image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
                    raise UnsupportedMedia()
                image.verify()
            with Image.open(raw, formats=[kind]) as image:
                image.load()
                image = ImageOps.exif_transpose(image)
                mode = "RGB" if kind == "JPEG" else "RGBA" if ("A" in image.getbands() or "transparency" in image.info) else "RGB"
                # Construct a fresh raster (no EXIF, ICC, comments, text, script/trailer data).
                clean = Image.new(mode, image.size)
                clean.paste(image.convert(mode))
                opts = {"quality": 90, "optimize": True} if kind == "JPEG" else {"quality": 90} if kind == "WEBP" else {"optimize": True}
                clean.save(final, format=kind, **opts)
                return clean.size
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, ValueError, UnidentifiedImageError, SyntaxError):
        raise UnsupportedMedia() from None


def verify_pdf(path):
    try:
        result = subprocess.run(
            [sys.executable, "-m", "mediafiles.pdfcheck", str(path)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=18, check=False,
        )
    except subprocess.TimeoutExpired:
        raise UnsafeMedia() from None
    except (OSError, subprocess.SubprocessError):
        raise ScanUnavailable() from None
    if result.returncode != 0:
        raise UnsafeMedia()


def read_boxes(fileobj, start, end):
    """Bounded ISO base media format box iterator. No untrusted seeks outside parent."""
    position = start
    count = 0
    while position < end:
        count += 1
        if count > 100000 or end - position < 8:
            raise UnsupportedMedia()
        fileobj.seek(position)
        size, kind = struct.unpack(">I4s", fileobj.read(8))
        header = 8
        if size == 1:
            if end - position < 16:
                raise UnsupportedMedia()
            size = struct.unpack(">Q", fileobj.read(8))[0]
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            raise UnsupportedMedia()
        if kind == b"uuid":
            # Private user extensions are not necessary for our video format.
            raise UnsupportedMedia()
        yield kind, position + header, position + size
        position += size


def verify_mp4(path):
    size = path.stat().st_size
    with path.open("rb") as f:
        boxes = list(read_boxes(f, 0, size))
        if not boxes or boxes[0][0] != b"ftyp":
            raise UnsupportedMedia()
        ftyp = boxes[0]
        if not 8 <= ftyp[2] - ftyp[1] <= 1024 or (ftyp[2]-ftyp[1]) % 4:
            raise UnsupportedMedia()
        f.seek(ftyp[1])
        typ = f.read(4)
        valid_brands = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"MSNV", b"dash", b"M4V ", b"heic"}
        # Reject QuickTime, HEIC images, 3gp and unsupported container brands.
        if typ not in valid_brands - {b"heic"}:
            raise UnsupportedMedia()
        moov = [box for box in boxes if box[0] == b"moov"]
        if len(moov) != 1 or not any(kind == b"mdat" and end > start for kind, start, end in boxes):
            raise UnsupportedMedia()
        video_track = False
        for kind, start, end in read_boxes(f, moov[0][1], moov[0][2]):
            if kind != b"trak":
                continue
            for kind2, start2, end2 in read_boxes(f, start, end):
                if kind2 != b"mdia":
                    continue
                for kind3, start3, end3 in read_boxes(f, start2, end2):
                    if kind3 == b"hdlr" and end3 - start3 >= 12:
                        f.seek(start3 + 8)
                        if f.read(4) == b"vide":
                            video_track = True
        if not video_track:
            raise UnsupportedMedia()
    # Probe the verified local MOV/MP4 container with external data references disabled.
    try:
        output = subprocess.run([
            "ffprobe", "-v", "error", "-f", "mov", "-enable_drefs", "0",
            "-use_absolute_path", "0", "-protocol_whitelist", "file",
            "-show_entries", "format=duration:stream=codec_type,width,height",
            "-of", "json", "-probesize", "2000000", "-analyzeduration", "5000000",
            str(path),
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, check=False)
    except FileNotFoundError:
        raise ScanUnavailable() from None
    except (OSError, subprocess.SubprocessError):
        raise UnsupportedMedia() from None
    if output.returncode or len(output.stdout) > 500000:
        raise UnsupportedMedia()
    try:
        info = json.loads(output.stdout)
        streams = info["streams"]
        video = next(x for x in streams if x.get("codec_type") == "video")
        width, height = video["width"], video["height"]
        duration = float(info["format"]["duration"])
        if not (1 <= width <= 8192 and 1 <= height <= 8192 and math.isfinite(duration) and duration > 0):
            raise ValueError
    except (KeyError, TypeError, ValueError, StopIteration, json.JSONDecodeError):
        raise UnsupportedMedia() from None
    return width, height, duration


def verify_upload(upload, directory):
    extension = Path(upload.name).suffix.lower()
    if extension not in FORMATS:
        raise UnsupportedMedia()
    mime, kind, limit, canonical_ext = FORMATS[extension]
    if (upload.content_type or "").lower().strip() != mime:
        raise UnsupportedMedia()
    if not 0 < upload.size <= limit:
        raise TooLarge() if upload.size > limit else UnsupportedMedia()
    directory = Path(directory)
    raw = directory / ("raw" + canonical_ext)
    size = 0
    upload.seek(0)
    with raw.open("xb") as out:
        for chunk in upload.chunks():
            size += len(chunk)
            if size > limit:
                raise TooLarge()
            out.write(chunk)
    if size != upload.size:
        raise UnsupportedMedia()
    scanned = malware_scan(raw)
    width = height = duration = None
    if mime.startswith("image/"):
        final = directory / ("clean" + canonical_ext)
        width, height = reencode_image(raw, final, kind)
        if not 0 < final.stat().st_size <= limit:
            raise TooLarge()
        # The exact re-encoded bytes that will be served are also scanned.
        scanned = malware_scan(final)
    else:
        final = raw
        if kind == "PDF":
            verify_pdf(final)
        elif kind == "MP4":
            width, height, duration = verify_mp4(final)
    sha = hashlib.sha256()
    with final.open("rb") as f:
        for block in iter(lambda: f.read(256 * 1024), b""):
            sha.update(block)
    return VerifiedFile(final, mime, canonical_ext, final.stat().st_size, sha.hexdigest(), scanned, width, height, duration)
