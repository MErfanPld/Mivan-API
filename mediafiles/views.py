import re
import tempfile
import uuid
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.http import FileResponse, StreamingHttpResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import BasePermission, AllowAny
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from accounts.permissions import has_grant
from accounts.authentication import SessionAuthentication401
from content.models import PublishedEntry
from content.services import create_entry, project
from .models import SecureMedia
from .storage import private_storage
from .validation import generated_key, verify_upload, scan_required
from inquiries.throttle import AtomicWindowThrottle


class Uploader(BasePermission):
    def has_permission(self, request, view):
        return has_grant(request.user, "media.upload")


class UploadThrottle(AtomicWindowThrottle):
    scope = "upload"
    namespace = "mivan-upload"
    def identifier(self, request):
        return request.user.pk


class UploadInput(serializers.Serializer):
    file = serializers.FileField(allow_empty_file=False)
    en = serializers.CharField(min_length=1, max_length=250)
    ar = serializers.CharField(min_length=1, max_length=250)

    def to_internal_value(self, data):
        if not hasattr(data, "getlist"):
            raise serializers.ValidationError("Expected multipart form data.")
        if set(data.keys()) != set(self.fields.keys()) or any(len(data.getlist(key)) != 1 for key in self.fields):
            raise serializers.ValidationError("Supply exactly one file, English label and Arabic label.")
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
        if getattr(settings,"QA_MODE",False):
            return Response({"detail":"Uploads are disabled in this synthetic QA environment; persistent scanned storage is required."},status=503)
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
                        "bytes": verified.bytes, "alt": {"en": data["en"], "ar": data["ar"]},
                        "derivatives": [], "verified": True, "checksum": verified.checksum,
                    }
                    if verified.width is not None:
                        fields.update(width=verified.width, height=verified.height)
                    if verified.duration is not None:
                        fields["duration"] = verified.duration
                    entry = create_entry({
                        "module": "Media", "en": data["en"], "ar": data["ar"],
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
    http_method_names = ["get", "head", "options"]

    def get(self, request, pk):
        obj = get_object_or_404(SecureMedia, pk=pk, entry__isnull=False)
        if not obj.validated_at or (scan_required() and not obj.scan_verified):
            raise Http404
        asset = f"/api/v1/media/{obj.pk}/"
        public = PublishedEntry.objects.filter(
            entry_id=obj.entry_id, module="Media", is_live=True, asset=asset,
        ).exists()
        authorized = has_grant(request.user, "media.upload") or has_grant(request.user, "content.read")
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
            size = storage.size(key)
        except (OSError, ValueError):
            raise Http404 from None
        if size != obj.byte_size or not size:
            raise Http404
        name = f"media-{obj.pk.hex}.{extension}"
        range_value = request.headers.get("Range")
        if range_value:
            interval = byte_interval(range_value, size)
            if interval is None:
                response = Response(status=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)
                response["Content-Range"] = f"bytes */{size}"
                response["Accept-Ranges"] = "bytes"
                return response
            start, end = interval
            response = StreamingHttpResponse(stream_range(storage, key, start, end-start+1), status=206, content_type=obj.mime)
            response["Content-Length"] = str(end-start+1)
            response["Content-Range"] = f"bytes {start}-{end}/{size}"
        else:
            try:
                response = FileResponse(storage.open(key, "rb"), content_type=obj.mime)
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
