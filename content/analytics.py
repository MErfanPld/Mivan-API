"""Bounded, site-wide browser pageviews with no visitor-level storage.

These are page views, not unique visitors, and not a full traffic audit.
Requests blocked by browsers, disabled JavaScript or throttling are not counted.
No IP, user ID, path, language, cookie or user agent is written to analytics.
"""
from datetime import timedelta
import re
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import connection
from django.db.models import Min
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.authentication import ExplicitCSRFAuthentication
from editorial.models import ArticleEditorial, EditorialSettings
from inquiries.throttle import AtomicWindowThrottle
from .catalog import visible_catalog_ids
from .models import DailyPageViews, PublishedEntry
from .services import public_generation
from .views import AdminView, require_module


MIVAN_ZONE = ZoneInfo("Asia/Muscat")
MAIN_PAGES = frozenset(("", "story", "company-profile", "contact", "products",
                        "manufacturing-technology", "privacy", "terms",
                        "sitemap", "trade/thank-you", "news", "articles"))
CATALOG_PAGES = ("CatalogGroups", "CatalogSubgroups", "CatalogBrands", "CatalogProducts")
PATH_RE = re.compile(r"(?:[a-z0-9][a-z0-9-]*(?:/[a-z0-9][a-z0-9-]*)*)?\Z", re.ASCII)
BOT_RE = re.compile(r"bot\b|crawler|spider|slurp|headless|lighthouse|preview|prerender|facebookexternalhit|curl/|wget/|python-requests|python-urllib|undici", re.I)


def current_day():
    return timezone.now().astimezone(MIVAN_ZONE).date()


def increment(day):
    # A single atomic UPSERT in PostgreSQL and SQLite prevents lost increments
    # even when several workers receive the first view of the same day.
    table = connection.ops.quote_name(DailyPageViews._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (day, views) VALUES (%s, 1) "
            f"ON CONFLICT (day) DO UPDATE SET views = {table}.views + 1",
            [day],
        )


def catalog_paths():
    key = f"analytics-catalog-paths-v1:{public_generation()}"
    paths = cache.get(key)
    if paths is None:
        visible = visible_catalog_ids()
        skus = PublishedEntry.objects.filter(is_live=True, module="CatalogSKUs", entry_id__in=visible)
        approved_products = {
            str(f.get("product")) for f in skus.values_list("fields", flat=True)
            if str(f.get("skuCode", "")).strip()
        }
        rows = PublishedEntry.objects.filter(is_live=True, module__in=CATALOG_PAGES, entry_id__in=visible)
        paths = {
            path for module, entry, path in rows.values_list("module", "entry_id", "path")
            if module != "CatalogProducts" or str(entry) in approved_products
        }
        cache.set(key, paths, timeout=300)
    return paths


def valid_news(path):
    # The root landing may be shown even with no published content. Child
    # routes are only eligible when the current editorial configuration allows them.
    cfg = EditorialSettings.objects.filter(pk=1, active=True).first()
    if not cfg:
        return False
    allowed = {c.get("slug") for c in cfg.categories if isinstance(c, dict) and c.get("active")}
    if path.startswith("news/category/"):
        wanted = path.removeprefix("news/category/")
        if wanted not in allowed:
            return False
        # The frontend does not expose category routes until at least one article
        # has a current editorial-approved publication.
        candidates = ArticleEditorial.objects.filter(published_version__isnull=False)
    else:
        article_slug = path.split("/", 1)[1]
        if "/" in article_slug:
            return False
        candidates = ArticleEditorial.objects.filter(published_version__isnull=False)
    snapshots = PublishedEntry.objects.filter(module="Articles", is_live=True)
    if not path.startswith("news/category/"):
        snapshots = snapshots.filter(slug=article_slug)
    published = dict(snapshots.values_list("entry_id", "version"))
    candidates = candidates.filter(entry_id__in=published)
    return any(row.published_metadata.get("category") in allowed and published.get(row.entry_id) == row.published_version
               for row in candidates.only("entry_id", "published_version", "published_metadata"))


def valid_path(path):
    if not isinstance(path, str) or len(path) > 255 or not PATH_RE.fullmatch(path):
        return False
    if path in MAIN_PAGES:
        return True
    if path.startswith("products/"):
        return path in catalog_paths()
    if path.startswith(("news/", "articles/")):
        return valid_news(path)
    return False


class PageviewThrottle(AtomicWindowThrottle):
    """Bound load across the shared backend peer, not a client-supplied IP.

    The infrastructure may proxy all users through one peer; use a sufficiently
    high limit and a short-lived HMAC cache counter. It is not an identity or
    a durable analytics record.
    """
    namespace = "mivan-analytics-pageview"
    scope = "analytics_pageview"

    def get_rate(self):
        return "600/min"

    def identifier(self, request):
        return request.META.get("REMOTE_ADDR", "unknown")


class Pageview(APIView):
    permission_classes = [AllowAny]
    authentication_classes = [ExplicitCSRFAuthentication]
    throttle_classes = [PageviewThrottle]
    http_method_names = ["post", "options"]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def post(self, request):
        # The frontend proxy already enforces browser same-origin for unsafe
        # methods; explicit CSRF authentication also runs for anonymous callers.
        if request.headers.get("Sec-Fetch-Site", "").lower() in {"cross-site", "same-site"}:
            raise PermissionDenied("Same-origin request required.")
        payload = request.data
        if not isinstance(payload, dict) or set(payload) != {"language", "path"}:
            raise ValidationError({"body": ["Expected language and path only."]})
        if not isinstance(payload["language"], str) or payload["language"] not in ("en", "ar", "fr", "ru"):
            raise ValidationError({"language": ["Unsupported locale."]})
        path = payload["path"]
        if not isinstance(path, str) or len(path) > 255 or not PATH_RE.fullmatch(path):
            raise ValidationError({"path": ["Invalid public path."]})
        ua = request.headers.get("User-Agent", "")
        purpose = " ".join((request.headers.get("Purpose", ""), request.headers.get("Sec-Purpose", ""))).lower()
        # Respond silently to preloads, obvious automated clients and missing UAs.
        # A determined bot may still imitate a browser; do not claim unique users.
        if not ua or BOT_RE.search(ua) or "prefetch" in purpose or "prerender" in purpose:
            return Response(status=204)
        if not valid_path(path):
            raise ValidationError({"path": ["Unknown public path."]})
        increment(current_day())
        return Response(status=204)


class DailyViewsReport(AdminView):
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        denied = require_module(request, "Analytics", "read")
        if denied:
            return denied
        params = request.query_params
        raw = params.get("days", "7")
        if set(params) - {"days"} or len(params.getlist("days")) > 1 or not re.fullmatch(r"[0-9]{1,2}", raw) or not 1 <= int(raw) <= 90:
            raise ValidationError({"days": ["Expected 1–90 days."]})
        today = current_day()
        start = today - timedelta(days=int(raw) - 1)
        counts = dict(DailyPageViews.objects.filter(day__range=(start, today)).values_list("day", "views"))
        since = DailyPageViews.objects.aggregate(start=Min("day"))["start"] or today
        # Earlier dates are padding for chart continuity; 'since' distinguishes
        # unobserved history from measured zero days.
        series = [{"date": d.isoformat(), "views": counts.get(d, 0)}
                  for d in (start + timedelta(days=i) for i in range(int(raw)))]
        return Response({"days": series, "today": counts.get(today, 0), "timezone": MIVAN_ZONE.key, "since": since.isoformat()})
