import os
from django.core.wsgi import get_wsgi_application
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
application=get_wsgi_application()
from .database_mode import assert_database_mode
assert_database_mode()
