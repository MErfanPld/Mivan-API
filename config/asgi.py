import os
from django.core.asgi import get_asgi_application
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
application=get_asgi_application()
from .database_mode import assert_database_mode
assert_database_mode()
