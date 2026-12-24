from django.db import connection
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.http import require_safe
from uuid import uuid4

@require_safe
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            if cursor.fetchone()[0]!=1: raise RuntimeError("db")
        key="health:"+uuid4().hex
        cache.set(key,"ok",10)
        value=cache.get(key)
        cache.delete(key)
        if value!="ok": raise RuntimeError("cache")
    except Exception:
        response=JsonResponse({"status":"unavailable"},status=503)
    else:
        response=JsonResponse({"status":"ok"})
    response["Cache-Control"]="no-store"
    return response
