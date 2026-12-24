from django.conf import settings

class SecurityHeadersMiddleware:
    def __init__(self,get_response): self.get_response=get_response
    def __call__(self,request):
        response=self.get_response(request)
        response.headers.setdefault("X-Content-Type-Options","nosniff")
        response.headers.setdefault("Permissions-Policy","camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/api/") and not request.path.startswith("/api/v1/seo/"):
            response.headers["X-Robots-Tag"]="noindex, nofollow"
        if request.path.startswith("/api/v1/admin/") or request.path.startswith("/api/v1/auth/") or request.path.startswith("/api/v1/inquiries/"):
            response.headers["Cache-Control"]="private, no-store"
            response.headers["X-Robots-Tag"]="noindex, nofollow"
        if getattr(settings,"QA_MODE",False):
            response.headers["X-MIVAN-Environment"]="qa-synthetic-only"
            response.headers["X-Robots-Tag"]="noindex, nofollow"
            response.headers["Cache-Control"]="private, no-store"
        return response
