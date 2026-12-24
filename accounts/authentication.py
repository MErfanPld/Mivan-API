from rest_framework.authentication import SessionAuthentication


class ExplicitCSRFAuthentication(SessionAuthentication):
    """Unlike DRF SessionAuthentication, also require CSRF on anonymous POSTs."""

    def authenticate(self, request):
        self.enforce_csrf(request)
        user = getattr(request._request, "user", None)
        if not user or not user.is_active:
            return None
        return user, None

    def authenticate_header(self, request):
        # Distinguish missing sessions (401) from explicit CSRF denials (403).
        return "Session"


class SessionAuthentication401(SessionAuthentication):
    def authenticate_header(self, request):
        return "Session"
