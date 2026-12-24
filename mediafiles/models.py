import uuid
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from .storage import private_storage


class SecureMedia(models.Model):
    """Physical uploaded file; downloadable only through the gated UUID URL."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry = models.OneToOneField("content.Entry", on_delete=models.CASCADE, related_name="secure_media", null=True, blank=True)
    storage_key = models.CharField(max_length=100, unique=True, editable=False)
    mime = models.CharField(max_length=40)
    byte_size = models.PositiveBigIntegerField()
    checksum = models.CharField(max_length=64)
    scan_verified = models.BooleanField(default=False)
    validated_at = models.DateTimeField(default=timezone.now)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration = models.FloatField(null=True, blank=True)


@receiver(post_delete, sender=SecureMedia)
def remove_file_after_commit(sender, instance, **kwargs):
    key = instance.storage_key
    # Delete only the generated storage keys; never take a path from client data.
    from .validation import generated_key
    if generated_key(key):
        transaction.on_commit(lambda: private_storage().delete(key))
