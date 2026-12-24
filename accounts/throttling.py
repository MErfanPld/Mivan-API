from django.core.cache import cache
from django.utils.crypto import salted_hmac
from rest_framework.throttling import SimpleRateThrottle

from .models import normalize_email


class LoginThrottle(SimpleRateThrottle):
    """Atomic first-attempt-window limits for login IP and email.

    Django Redis cache add/incr are atomic per counter in production. Both
    successful and failed credential submissions count, after the CSRF check.
    """
    scope = "login"

    def get_cache_key(self, request, view):
        return None

    def _count(self, identifier, expires):
        digest = salted_hmac("mivan.login.throttle", identifier).hexdigest()
        key = f"auth-login:{digest}"
        if cache.add(key, 1, timeout=expires):
            return 1
        try:
            return cache.incr(key)
        except ValueError:
            if cache.add(key, 1, timeout=expires):
                return 1
            return cache.incr(key)

    def allow_credentials(self, request, email=None):
        if self.rate is None:
            return True
        expires = int(self.duration)
        self._wait = expires
        identifiers = ["ip:" + str(self.get_ident(request) or "unknown")]
        if isinstance(email, str):
            email = normalize_email(email)[:254]
            if email:
                identifiers.append("email:" + email)
        counts = [self._count(identifier, expires) for identifier in identifiers]
        return all(count <= self.num_requests for count in counts)

    def allow_request(self, request, view):
        body = request.data
        return self.allow_credentials(request, body.get("email") if isinstance(body, dict) else None)

    def wait(self):
        return getattr(self, "_wait", None)
