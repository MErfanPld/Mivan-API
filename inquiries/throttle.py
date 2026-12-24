from django.core.cache import cache
from django.utils.crypto import salted_hmac
from rest_framework.throttling import SimpleRateThrottle


class AtomicWindowThrottle(SimpleRateThrottle):
    """First-attempt window. Shared production Redis add/incr are atomic."""

    namespace = "mivan"
    def get_cache_key(self, request, view):
        return None

    def identifier(self, request):
        raise NotImplementedError

    def allow_request(self, request, view):
        if self.rate is None:
            return True
        key = self.namespace + ":" + salted_hmac(self.namespace, str(self.identifier(request))).hexdigest()
        timeout = int(self.duration)
        self._wait = timeout
        if cache.add(key, 1, timeout=timeout):
            count = 1
        else:
            try:
                count = cache.incr(key)
            except ValueError:
                # The prior window expired between add/incr. Retry once.
                count = 1 if cache.add(key, 1, timeout=timeout) else cache.incr(key)
        return count <= self.num_requests

    def wait(self):
        return getattr(self, "_wait", None)


class InquiryThrottle(AtomicWindowThrottle):
    scope = "inquiry"
    namespace = "mivan-inquiry"
    def identifier(self, request):
        return self.get_ident(request) or "unknown"
