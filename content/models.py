"""Editorial drafts and independently versioned public projections."""
import uuid
from django.db import models
from django.db.models import Q
from .catalog import CATALOG_MODULES

PUBLIC_MODULES = (
    "Pages", "Sections", "Menus", "Settings", "Videos", "Banners", "Sliders",
    "Products", "Categories", "Flavors", "Packaging", "Specifications",
    "Factory", "Production", "Certificates", "Articles", "Media", "Catalogs", "SEO",
) + CATALOG_MODULES
MODULE_CHOICES = [(name, name) for name in PUBLIC_MODULES]


class Entry(models.Model):
    """The mutable draft. Publishing never exposes fields from this table."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    module = models.CharField(max_length=32, choices=MODULE_CHOICES)
    en = models.TextField()
    ar = models.TextField()
    fr = models.TextField(blank=True, default="")
    ru = models.TextField(blank=True, default="")
    fields = models.JSONField(default=dict)
    asset = models.CharField(max_length=512, blank=True, default="")
    # Derived natural keys make route, category and group queries indexable.
    path = models.CharField(max_length=255, blank=True, default="")
    slug = models.CharField(max_length=128, blank=True, default="")
    group = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=10, choices=[("draft", "draft"), ("published", "published"), ("archived", "archived")], default="draft")
    version = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "id"]
        indexes = [
            models.Index(fields=["module", "status", "-updated_at"], name="content_mod_stat_updated"),
            models.Index(fields=["module", "path"], name="content_mod_path"),
            models.Index(fields=["module", "slug"], name="content_mod_slug"),
            models.Index(fields=["module", "group"], name="content_mod_group"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["module", "path"], condition=Q(module__in=["Pages", "SEO"]), name="content_unique_page_path"),
            models.UniqueConstraint(fields=["module", "slug"], condition=Q(module__in=["Categories", "Products", "Articles"]), name="content_unique_slug"),
            models.UniqueConstraint(fields=["module", "slug"], condition=Q(module__in=CATALOG_MODULES), name="content_unique_catalog_slug"),
            models.UniqueConstraint(fields=["module", "slug"], condition=Q(module="Settings"), name="content_settings_singleton"),
        ]

    def __str__(self):
        return f"{self.module}: {self.en[:70]}"


class PublishedEntry(models.Model):
    """Append-only public data/version. The is_live marker is the only mutable field."""
    id = models.BigAutoField(primary_key=True)
    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="publications")
    module = models.CharField(max_length=32, choices=MODULE_CHOICES)
    en = models.TextField()
    ar = models.TextField()
    fr = models.TextField(blank=True, default="")
    ru = models.TextField(blank=True, default="")
    fields = models.JSONField(default=dict)
    asset = models.CharField(max_length=512, blank=True, default="")
    path = models.CharField(max_length=255, blank=True, default="")
    slug = models.CharField(max_length=128, blank=True, default="")
    group = models.CharField(max_length=128, blank=True, default="")
    version = models.PositiveBigIntegerField()
    is_live = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-updated_at", "entry_id"]
        indexes = [
            models.Index(fields=["is_live", "module", "-updated_at"], name="pub_live_module_updated"),
            models.Index(fields=["is_live", "module", "path"], name="pub_live_module_path"),
            models.Index(fields=["is_live", "module", "slug"], name="pub_live_module_slug"),
            models.Index(fields=["is_live", "module", "group"], name="pub_live_module_group"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["entry", "version"], name="pub_entry_version"),
            models.UniqueConstraint(fields=["entry"], condition=Q(is_live=True), name="pub_one_live_entry"),
            models.UniqueConstraint(fields=["module", "path"], condition=Q(is_live=True, module__in=["Pages", "SEO"]), name="pub_unique_live_path"),
            models.UniqueConstraint(fields=["module", "slug"], condition=Q(is_live=True,module__in=CATALOG_MODULES),name="pub_unique_catalog_slug"),
            models.UniqueConstraint(fields=["module", "slug"], condition=Q(is_live=True, module__in=["Categories", "Products", "Articles", "Settings"]), name="pub_unique_live_slug"),
        ]


class EntryReference(models.Model):
    """Reference integrity covers current drafts and the independently live revision."""
    source = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="references")
    target = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="incoming_references")
    kind = models.CharField(max_length=10, choices=[("draft", "Draft"), ("published", "Published")])
    field = models.CharField(max_length=90)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "target", "kind", "field"], name="content_unique_reference")]
        indexes = [models.Index(fields=["target", "kind"], name="content_reference_target")]


class ContentGeneration(models.Model):
    """One transactional, shared invalidation counter for ETags and cached public lists."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    version = models.PositiveBigIntegerField(default=1)


class DailyPageViews(models.Model):
    """Anonymous site-wide pageview counts. No visitor or per-hit records."""
    day = models.DateField(primary_key=True)
    views = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["day"]
