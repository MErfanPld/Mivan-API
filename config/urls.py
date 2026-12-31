from django.contrib import admin
from django.urls import include,path
from django.http import FileResponse
from django.conf import settings
from django.views.decorators.http import require_safe
from .health import health
from .seo import seo_manifest,seo_sitemap,frontend_robots,api_robots
from content.analytics import Pageview,DailyViewsReport

@require_safe
def schema(request):
    response=FileResponse(open(settings.BASE_DIR/"docs"/"openapi.yaml","rb"),content_type="application/json")
    response["Cache-Control"]="public, max-age=300"
    response["X-Content-Type-Options"]="nosniff"
    return response

urlpatterns=[
    path("admin/",admin.site.urls),
    path("healthz/",health),
    path("robots.txt",api_robots),
    path("api/v1/schema/",schema),
    path("api/v1/analytics/pageview/",Pageview.as_view(),name="analytics-pageview"),
    path("api/v1/admin/analytics/pageviews/",DailyViewsReport.as_view(),name="admin-pageviews"),
    path("api/v1/seo/manifest/",seo_manifest),
    path("api/v1/seo/sitemap.xml",seo_sitemap),
    path("api/v1/seo/robots.txt",frontend_robots),
    path("api/v1/auth/",include("accounts.urls")),
    path("api/v1/",include("content.urls")),
    path("api/v1/",include("editorial.urls")),
    path("api/v1/",include("inquiries.urls")),
    path("api/v1/",include("mediafiles.urls")),
]

handler400="config.errors.bad_request"
handler403="config.errors.forbidden"
handler404="config.errors.not_found"
handler500="config.errors.server_error"
