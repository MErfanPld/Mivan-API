import hashlib
import re
import tempfile
import uuid
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.http import FileResponse, StreamingHttpResponse, Http404, HttpResponse, HttpResponseNotModified
from django.shortcuts import get_object_or_404
from django.utils.http import parse_etags
from rest_framework import serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import BasePermission, AllowAny
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from accounts.permissions import can_access
from accounts.authentication import SessionAuthentication401
from content.models import Entry, PublishedEntry
from content.services import create_entry, project
from .models import SecureMedia
from .storage import private_storage
from .validation import generated_key, verify_upload, scan_required
from inquiries.throttle import AtomicWindowThrottle


class Uploader(BasePermission):
    def has_permission(self, request, view):
        return can_access(request.user, "Media", "create")


class UploadThrottle(AtomicWindowThrottle):
    scope = "upload"
    namespace = "mivan-upload"
    def identifier(self, request):
        return request.user.pk


class MediaReadThrottle(AtomicWindowThrottle):
    """Bounded independent rate for public media/byte ranges through a
    shared SSR proxy. Never trust a client-supplied forwarding header.
    """
    scope = "media_read"
    namespace = "mivan-media-read"

    def identifier(self, request):
        return request.META.get("REMOTE_ADDR","unknown")


class UploadInput(serializers.Serializer):
    file = serializers.FileField(allow_empty_file=False)
    en = serializers.CharField(min_length=1, max_length=250)
    ar = serializers.CharField(min_length=1, max_length=250)
    fr = serializers.CharField(required=False, allow_blank=True, max_length=250, default="")
    ru = serializers.CharField(required=False, allow_blank=True, max_length=250, default="")

    def to_internal_value(self, data):
        if not hasattr(data, "getlist"):
            raise serializers.ValidationError("Expected multipart form data.")
        keys=set(data.keys())
        if not {"file","en","ar"}<=keys<=set(self.fields.keys()) or any(len(data.getlist(key))!=1 for key in keys):
            raise serializers.ValidationError("Supply exactly one file, English/Arabic labels and optional French/Russian labels.")
        return super().to_internal_value(data)


class NoStoreView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Pragma"] = "no-cache"
        return response


class UploadView(NoStoreView):
    parser_classes = [MultiPartParser]
    permission_classes = [Uploader]
    authentication_classes = [SessionAuthentication401]
    throttle_classes = [UploadThrottle, UserRateThrottle]
    http_method_names = ["post", "options"]

    def post(self, request):
        serializer = UploadInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        storage = private_storage()
        saved = None
        try:
            with tempfile.TemporaryDirectory(prefix="mivan-upload-") as temp:
                verified = verify_upload(data["file"], temp)
                identifier = uuid.uuid4()
                key = "uploads/" + identifier.hex + verified.ext
                asset = f"/api/v1/media/{identifier}/"
                with transaction.atomic():
                    with verified.path.open("rb") as handle:
                        saved = storage.save(key, File(handle))
                    if saved != key:
                        raise RuntimeError("Storage did not preserve the generated key.")
                    media = SecureMedia.objects.create(
                        id=identifier, storage_key=key, mime=verified.mime,
                        byte_size=verified.bytes, checksum=verified.checksum,
                        scan_verified=verified.scanned, width=verified.width,
                        height=verified.height, duration=verified.duration,
                    )
                    fields = {
                        "mediaId": str(identifier), "storageKey": key, "mime": verified.mime,
                        "bytes": verified.bytes, "alt": {l:data[l] for l in ("en","ar","fr","ru")},
                        "derivatives": [], "verified": True, "checksum": verified.checksum,
                    }
                    if verified.width is not None:
                        fields.update(width=verified.width, height=verified.height)
                    if verified.duration is not None:
                        fields["duration"] = verified.duration
                    entry = create_entry({
                        "module": "Media", **{l:data[l] for l in ("en","ar","fr","ru")},
                        "fields": fields, "asset": asset,
                    }, actor=request.user, trusted_media=True)
                    media.entry = entry
                    media.save(update_fields=["entry"])
                    output = project(entry)
        except Exception:
            if saved is not None:
                storage.delete(saved)
            raise
        return Response(output, status=status.HTTP_201_CREATED)


def byte_interval(value, file_size):
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value)
    if not match:
        return None
    first, last = match.groups()
    if not first and not last:
        return None
    if not first:
        take = int(last)
        if take <= 0:
            return None
        return max(0, file_size-take), file_size-1
    start = int(first)
    end = int(last) if last else file_size-1
    if start >= file_size or end < start:
        return None
    return start, min(end, file_size-1)


def stream_range(storage, key, start, length):
    with storage.open(key, "rb") as source:
        source.seek(start)
        remaining = length
        while remaining:
            content = source.read(min(remaining, 64*1024))
            if not content:
                break
            yield content
            remaining -= len(content)


class DownloadView(NoStoreView):
    permission_classes = [AllowAny]
    throttle_classes = [MediaReadThrottle]
    http_method_names = ["get", "head", "options"]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        # Revalidation is permitted only for an authorized, validated LIVE
        # public asset. Every private, denied, range-error or throttle response
        # remains no-store. Never cache a private preview.
        if getattr(self,"_live_public_etag",None) and response.status_code in (200,206,304):
            response["Cache-Control"]="public, max-age=0, must-revalidate"
            response["ETag"]=self._live_public_etag
            if "Pragma" in response:
                del response["Pragma"]
        return response

    def get(self, request, pk):
        obj = get_object_or_404(SecureMedia, pk=pk, entry__isnull=False)
        if not obj.validated_at or (scan_required() and not obj.scan_verified):
            raise Http404
        asset = f"/api/v1/media/{obj.pk}/"
        public = PublishedEntry.objects.filter(
            entry_id=obj.entry_id, module="Media", is_live=True, asset=asset,
        ).exists()
        authorized = can_access(request.user, "Media", "read")
        if authorized and not can_access(request.user,"RestrictedCatalog","read"):
            from content.views import restricted_entries
            if Entry.objects.filter(pk=obj.entry_id).filter(restricted_entries()).exists():
                authorized=False
        if not public and not authorized and can_access(request.user,"RestrictedCatalog","read"):
            from content.catalog import restricted_media_allowed
            authorized=restricted_media_allowed(obj.entry_id)
        if not public and not authorized:
            raise Http404
        allowed = {"image/jpeg":"jpg", "image/png":"png", "image/webp":"webp", "application/pdf":"pdf", "video/mp4":"mp4"}
        extension = allowed.get(obj.mime)
        key = obj.storage_key
        if not extension or not generated_key(key) or not key.endswith("." + extension):
            raise Http404
        storage = private_storage()
        try:
            from pathlib import Path
            root = Path(settings.PRIVATE_MEDIA_ROOT).resolve()
            physical = Path(storage.path(key))
            if physical.is_symlink() or not physical.resolve().is_relative_to(root) or not physical.is_file():
                raise Http404
            info = physical.stat()
            size = info.st_size
        except (OSError, ValueError):
            raise Http404 from None
        if size != obj.byte_size or not size:
            raise Http404
        name = f"media-{obj.pk.hex}.{extension}"
        if public:
            # The verified storage key is immutable. Include file identity and
            # mtime in addition to the verified digest so an on-disk replace
            # cannot accidentally reuse a previous cache validator.
            digest=hashlib.sha256(f"{obj.pk}:{obj.checksum}:{size}:{info.st_ino}:{info.st_mtime_ns}".encode()).hexdigest()
            self._live_public_etag=f'"{digest}"'
            supplied=parse_etags(request.headers.get("If-None-Match",""))
            if "*" in supplied or any(tag.removeprefix("W/")==self._live_public_etag for tag in supplied):
                # Crucially, public-live authorization, scanner and storage
                # checks already ran above. An unpublished row must never
                # return 304 to a browser holding an old validator.
                r=HttpResponseNotModified()
                r["Content-Security-Policy"]="default-src 'none'; sandbox"
                r["Cross-Origin-Resource-Policy"]="same-site"
                r["Accept-Ranges"]="bytes"
                return r
        range_value = request.headers.get("Range")
        if_range=request.headers.get("If-Range")
        if range_value and if_range and if_range != getattr(self,"_live_public_etag",None):
            # We publish a strong ETag, not Last-Modified; an unknown or
            # stale validator must receive a complete representation.
            range_value=None
        if range_value:
            interval = byte_interval(range_value, size)
            if interval is None:
                response = Response(status=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)
                response["Content-Range"] = f"bytes */{size}"
                response["Accept-Ranges"] = "bytes"
                return response
            start, end = interval
            if request.method=="HEAD":
                response=HttpResponse(status=206,content_type=obj.mime)
            else:
                response = StreamingHttpResponse(stream_range(storage, key, start, end-start+1), status=206, content_type=obj.mime)
            response["Content-Length"] = str(end-start+1)
            response["Content-Range"] = f"bytes {start}-{end}/{size}"
        else:
            try:
                response = HttpResponse(content_type=obj.mime) if request.method=="HEAD" else FileResponse(storage.open(key, "rb"), content_type=obj.mime)
            except (OSError, ValueError):
                raise Http404 from None
            response["Content-Length"] = str(size)
        # PDF is downloaded, not rendered in the privileged origin.
        disposition = "attachment" if obj.mime == "application/pdf" else "inline"
        response["Content-Disposition"] = f'{disposition}; filename="{name}"'
        response["Accept-Ranges"] = "bytes"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cross-Origin-Resource-Policy"] = "same-site"
        return response
