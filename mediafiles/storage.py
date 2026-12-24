from django.conf import settings
from django.core.files.storage import FileSystemStorage


def private_storage():
    # The private root is deliberately not exposed by the public static media route.
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT, file_permissions_mode=0o600, directory_permissions_mode=0o700)
