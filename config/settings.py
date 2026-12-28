import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
def boolean(name, default=False):
    return os.environ.get(name, str(int(default))).lower() in {"1", "true", "yes", "on"}
def csv(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]

DEBUG = boolean("DJANGO_DEBUG", False)
TESTING = boolean("DJANGO_TESTING", False)
PRODUCTION = boolean("DJANGO_PRODUCTION", False)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if PRODUCTION:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required in production.")
    SECRET_KEY = "local-development-only-not-a-production-secret"
if PRODUCTION and (DEBUG or TESTING or len(SECRET_KEY) < 50 or SECRET_KEY.startswith("local-")):
    raise ImproperlyConfigured("Production requires a strong secret key and DEBUG/TESTING off.")
ALLOWED_HOSTS = csv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver" if not PRODUCTION else "")
if PRODUCTION and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Specify explicit production allowed hosts.")
SITE_URL = os.environ.get("MIVAN_SITE_URL", "http://localhost:3000").rstrip("/")
API_BASE_URL = os.environ.get("MIVAN_API_URL", "http://localhost:8000").rstrip("/")
if PRODUCTION and (not SITE_URL.startswith("https://") or not API_BASE_URL.startswith("https://")):
    raise ImproperlyConfigured("Set production HTTPS site and API URLs.")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "corsheaders", "rest_framework", "accounts", "content", "inquiries", "mediafiles", "editorial",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.SecurityHeadersMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND":"django.template.backends.django.DjangoTemplates","DIRS":[],"APP_DIRS":True,
    "OPTIONS":{"context_processors":["django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth","django.contrib.messages.context_processors.messages"]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "accounts.Account"
if os.environ.get("POSTGRES_HOST"):
    DATABASES = {"default": {
        "ENGINE":"django.db.backends.postgresql", "NAME":os.getenv("POSTGRES_DB","mivan"),
        "USER":os.getenv("POSTGRES_USER","mivan"),"PASSWORD":os.getenv("POSTGRES_PASSWORD",""),
        "HOST":os.environ["POSTGRES_HOST"],"PORT":os.getenv("POSTGRES_PORT","5432"),
        "CONN_MAX_AGE":60, "CONN_HEALTH_CHECKS":True,
        "OPTIONS":{"connect_timeout":5},
    }}
elif PRODUCTION:
    raise ImproperlyConfigured("Production requires PostgreSQL.")
else:
    DATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":os.getenv("SQLITE_PATH",str(BASE_DIR/"db.sqlite3")),"OPTIONS":{"timeout":20}}}
if PRODUCTION and not os.getenv("POSTGRES_PASSWORD"):
    raise ImproperlyConfigured("POSTGRES_PASSWORD required.")
REDIS_URL=os.getenv("REDIS_URL","")
if REDIS_URL:
    CACHES={"default":{"BACKEND":"django.core.cache.backends.redis.RedisCache","LOCATION":REDIS_URL,"TIMEOUT":300,"KEY_PREFIX":"mivan-v1"}}
elif PRODUCTION:
    raise ImproperlyConfigured("Production requires shared Redis cache for throttling.")
else:
    CACHES={"default":{"BACKEND":"django.core.cache.backends.locmem.LocMemCache","LOCATION":"mivan-local"}}
AUTH_PASSWORD_VALIDATORS=[
    {"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator","OPTIONS":{"min_length":12}},
    {"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher","django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher"]
LANGUAGE_CODE="en-us"
TIME_ZONE="UTC"
USE_I18N=True
USE_TZ=True
STATIC_URL="/static/"
STATIC_ROOT=BASE_DIR/"staticfiles"
MEDIA_URL="/media/"
MEDIA_ROOT=Path(os.environ.get("MIVAN_MEDIA_ROOT",BASE_DIR/"media"))
PRIVATE_MEDIA_ROOT=Path(os.environ.get("MIVAN_PRIVATE_MEDIA_ROOT",BASE_DIR/"private-media"))
STORAGES={"default":{"BACKEND":"django.core.files.storage.FileSystemStorage"},"staticfiles":{"BACKEND":"whitenoise.storage.CompressedManifestStaticFilesStorage"}}
DEFAULT_AUTO_FIELD="django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY=True
SESSION_COOKIE_SECURE=PRODUCTION
SESSION_COOKIE_SAMESITE="Lax"
SESSION_COOKIE_AGE=8*3600
SESSION_SAVE_EVERY_REQUEST=False
CSRF_COOKIE_SECURE=PRODUCTION
CSRF_COOKIE_SAMESITE="Lax"
CSRF_COOKIE_HTTPONLY=False
CSRF_TRUSTED_ORIGINS=csv("CSRF_TRUSTED_ORIGINS")
CORS_ALLOWED_ORIGINS=csv("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS=True
CORS_URLS_REGEX=r"^/api/"
CORS_ALLOW_ALL_ORIGINS=False
SECURE_SSL_REDIRECT=PRODUCTION
SECURE_REDIRECT_EXEMPT=[r"^healthz/$"]
SECURE_HSTS_SECONDS=31536000 if PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS=PRODUCTION
SECURE_HSTS_PRELOAD=False
SECURE_CONTENT_TYPE_NOSNIFF=True
SECURE_REFERRER_POLICY="strict-origin-when-cross-origin"
X_FRAME_OPTIONS="DENY"
if boolean("TRUST_REVERSE_PROXY",False):
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO","https")
# Explicitly configured trusted proxy only; application throttles use REMOTE_ADDR by default.
REST_FRAMEWORK={
    "DEFAULT_AUTHENTICATION_CLASSES":["accounts.authentication.SessionAuthentication401"],
    "DEFAULT_PERMISSION_CLASSES":["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES":["rest_framework.throttling.AnonRateThrottle","rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES":{"anon":"120/min","user":"300/min","login":"10/min","inquiry":"5/hour","upload":"20/hour","public_content":os.getenv("MIVAN_PUBLIC_CONTENT_RATE","1200/min"),"media_read":os.getenv("MIVAN_MEDIA_READ_RATE","2400/min")},
    "NUM_PROXIES":int(os.getenv("DRF_NUM_PROXIES","0")),
    "DEFAULT_RENDERER_CLASSES":["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES":["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER":"config.errors.exception_handler",
}
FILE_UPLOAD_MAX_MEMORY_SIZE=2*1024*1024
DATA_UPLOAD_MAX_MEMORY_SIZE=2*1024*1024
DATA_UPLOAD_MAX_NUMBER_FIELDS=200
DATA_UPLOAD_MAX_NUMBER_FILES=1
EMAIL_BACKEND=os.getenv("EMAIL_BACKEND","django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST=os.getenv("EMAIL_HOST","localhost")
EMAIL_PORT=int(os.getenv("EMAIL_PORT","587"))
EMAIL_USE_TLS=boolean("EMAIL_USE_TLS",True)
EMAIL_HOST_USER=os.getenv("EMAIL_HOST_USER","")
EMAIL_HOST_PASSWORD=os.getenv("EMAIL_HOST_PASSWORD","")
EMAIL_TIMEOUT=10
DEFAULT_FROM_EMAIL=os.getenv("DEFAULT_FROM_EMAIL","noreply@example.invalid")
MIVAN_INQUIRY_RECIPIENTS=csv("MIVAN_INQUIRY_RECIPIENTS")
MIVAN_TRADE_INQUIRY_RECIPIENTS=csv("MIVAN_TRADE_INQUIRY_RECIPIENTS")
MIVAN_CLAMAV_COMMAND=os.getenv("MIVAN_CLAMAV_COMMAND","")
MIVAN_REQUIRE_SCAN=PRODUCTION or boolean("MIVAN_REQUIRE_SCAN",False)
if PRODUCTION and not MIVAN_CLAMAV_COMMAND and MIVAN_REQUIRE_SCAN:
    raise ImproperlyConfigured("Production requires an approved malware scanner command.")

# External AI/editorial automation is disabled unless an administrator provisions a token hash.
MIVAN_EDITORIAL_TOKEN_SHA256=os.getenv("MIVAN_EDITORIAL_TOKEN_SHA256","")
