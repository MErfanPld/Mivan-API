import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone


class Inquiry(models.Model):
    class Topic(models.TextChoices):
        CONTACT = "contact"
        TRADE = "trade"
        DISTRIBUTION = "distribution"

    class Language(models.TextChoices):
        EN = "en"
        AR = "ar"
        FR = "fr"
        RU = "ru"

    class Status(models.TextChoices):
        NEW = "new"
        ASSIGNED = "assigned"
        CLOSED = "closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=90)
    email = models.EmailField(max_length=254)
    topic = models.CharField(max_length=12, choices=Topic.choices)
    language = models.CharField(max_length=2, choices=Language.choices)
    message = models.TextField(max_length=2000)
    trade_details = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.NEW)
    notes = models.TextField(max_length=5000, blank=True, default="")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="assigned_inquiries", blank=True, null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["status", "-created_at"]), models.Index(fields=["topic", "-created_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(topic__in=["contact","trade","distribution"]), name="inquiry_valid_topic"),
            models.CheckConstraint(condition=models.Q(language__in=["en","ar","fr","ru"]), name="inquiry_valid_language"),
            models.CheckConstraint(condition=models.Q(status__in=["new","assigned","closed"]), name="inquiry_valid_status"),
        ]


class InquiryNotice(models.Model):
    """Durable, PII-free notification job, deleted when its inquiry is deleted."""

    inquiry = models.OneToOneField(Inquiry, related_name="notification", on_delete=models.CASCADE)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
