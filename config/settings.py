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
QA_MODE = boolean("MIVAN_QA_MODE", False)
QA_EPHEMERAL_SQLITE = boolean("MIVAN_QA_EPHEMERAL_SQLITE", False)
QA_LOCAL_LOOPBACK = boolean("MIVAN_QA_LOCAL_LOOPBACK", False)
if QA_LOCAL_LOOPBACK and (not QA_MODE or PRODUCTION or os.getenv("RENDER_EXTERNAL_HOSTNAME") or os.getenv("RENDER_EXTERNAL_URL") or os.getenv("RENDER")):
    raise ImproperlyConfigured("QA loopback testing is local-only; forbidden in hosted or production environments.")
if QA_MODE and (PRODUCTION or DEBUG or TESTING):
    raise ImproperlyConfigured("QA is a separate HTTPS test environment; disable production, debug and Django testing flags.")
if QA_EPHEMERAL_SQLITE and not QA_MODE:
    raise ImproperlyConfigured("Ephemeral QA SQLite requires explicit QA mode.")
SECURE_HOSTED = PRODUCTION or QA_MODE
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if SECURE_HOSTED:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required in hosted environments.")
    SECRET_KEY = "local-development-only-not-a-production-secret"
# Render generates 256-bit base64 secrets (44 chars); QA accepts that
# entropy-length encoding while retaining the existing 50+ production rule.
if SECURE_HOSTED and (DEBUG or TESTING or len(SECRET_KEY) < (50 if PRODUCTION else 43) or SECRET_KEY.startswith(("local-","replace-"))):
    raise ImproperlyConfigured("Hosted environments require a strong secret key and DEBUG/TESTING off.")

# Use only the exact Render-managed hostname in QA; never trust a wildcard.
render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "") if QA_MODE else ""
render_url = os.getenv("RENDER_EXTERNAL_URL", "") if QA_MODE else ""
ALLOWED_HOSTS = csv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver" if not SECURE_HOSTED else "")
if render_host and render_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(render_host)
if SECURE_HOSTED and (not ALLOWED_HOSTS or any("*" in h or h.startswith(".") or "/" in h for h in ALLOWED_HOSTS)):
    raise ImproperlyConfigured("Specify explicit hosted allowed hosts.")
SITE_URL = os.environ.get("MIVAN_SITE_URL", "http://localhost:3000").rstrip("/")
API_BASE_URL = os.environ.get("MIVAN_API_URL", render_url or "http://localhost:8000").rstrip("/")

def exact_https_origin(value):
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(value)
        return bool(parts.scheme=="https" and parts.hostname and not parts.username and not parts.password
                    and not parts.path and not parts.query and not parts.fragment and "*" not in value
                    and "\\" not in value and not any(ch.isspace() for ch in value) and parts.port in (None,443))
    except ValueError:
        return False

def exact_loopback_origin(value):
    from urllib.parse import urlsplit
    try:
        parts=urlsplit(value)
        return bool(parts.scheme=="http" and parts.hostname in {"localhost","127.0.0.1","::1"} and
                    not parts.username and not parts.password and not parts.path and not parts.query and not parts.fragment and parts.port)
    except ValueError:
        return False

validate_origin=exact_loopback_origin if QA_LOCAL_LOOPBACK else exact_https_origin
if QA_LOCAL_LOOPBACK and (not QA_EPHEMERAL_SQLITE or any(h not in {"localhost","127.0.0.1","[::1]"} for h in ALLOWED_HOSTS)):
    raise ImproperlyConfigured("Local QA requires loopback hosts and a dedicated ephemeral SQLite DB.")
if SECURE_HOSTED and not all(validate_origin(u) for u in (SITE_URL,API_BASE_URL)):
    raise ImproperlyConfigured("Set exact hosted HTTPS origins (only explicit local QA accepts loopback HTTP).")
if QA_MODE and not any(h==__import__("urllib.parse",fromlist=["urlsplit"]).urlsplit(API_BASE_URL).hostname for h in ALLOWED_HOSTS):
    raise ImproperlyConfigured("QA API hostname must be in ALLOWED_HOSTS.")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "corsheaders", "rest_framework", "accounts", "content", "inquiries", "mediafiles",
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
DATABASE_URL=os.getenv("DATABASE_URL", "")
if QA_MODE and QA_EPHEMERAL_SQLITE and (DATABASE_URL or os.environ.get("POSTGRES_HOST")):
    raise ImproperlyConfigured("Choose either dedicated PostgreSQL or explicitly ephemeral QA SQLite, not both.")
if DATABASE_URL:
    from .database_url import postgres_database_url
    DATABASES={"default":postgres_database_url(DATABASE_URL,ssl_root_cert=os.getenv("DB_SSL_ROOT_CERT",""),max_age=30 if QA_MODE else 60)}
elif os.environ.get("POSTGRES_HOST"):
    DATABASES = {"default": {
        "ENGINE":"django.db.backends.postgresql", "NAME":os.getenv("POSTGRES_DB","mivan"),
        "USER":os.getenv("POSTGRES_USER","mivan"),"PASSWORD":os.getenv("POSTGRES_PASSWORD",""),
        "HOST":os.environ["POSTGRES_HOST"],"PORT":os.getenv("POSTGRES_PORT","5432"),
        "CONN_MAX_AGE":30 if QA_MODE else 60, "CONN_HEALTH_CHECKS":True,
        "OPTIONS":{"connect_timeout":5,**({"sslmode":"require"} if QA_MODE else {})},
    }}
elif PRODUCTION or (QA_MODE and not QA_EPHEMERAL_SQLITE):
    raise ImproperlyConfigured("Hosted environment requires dedicated PostgreSQL, unless explicit ephemeral QA SQLite is selected.")
else:
    # Never accidentally reuse the local development database in QA.
    sqlite_path=(os.getenv("MIVAN_QA_SQLITE_PATH","/tmp/mivan-qa.sqlite3") if QA_MODE else os.getenv("SQLITE_PATH",str(BASE_DIR/"db.sqlite3")))
    DATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":sqlite_path,"OPTIONS":{"timeout":20}}}
if SECURE_HOSTED and DATABASES["default"]["ENGINE"].endswith("postgresql") and not DATABASES["default"]["PASSWORD"]:
    raise ImproperlyConfigured("Hosted PostgreSQL password required.")
QA_STORAGE_KIND="ephemeral-sqlite" if QA_EPHEMERAL_SQLITE else "postgresql"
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
SESSION_COOKIE_SECURE=SECURE_HOSTED and not QA_LOCAL_LOOPBACK
SESSION_COOKIE_SAMESITE="Lax"
SESSION_COOKIE_AGE=8*3600
SESSION_SAVE_EVERY_REQUEST=False
CSRF_COOKIE_SECURE=SECURE_HOSTED and not QA_LOCAL_LOOPBACK
CSRF_COOKIE_SAMESITE="Lax"
CSRF_COOKIE_HTTPONLY=False
CSRF_TRUSTED_ORIGINS=csv("CSRF_TRUSTED_ORIGINS")
CORS_ALLOWED_ORIGINS=csv("CORS_ALLOWED_ORIGINS")
if QA_MODE:
    # Frontend uses a same-origin rewrite. Exact origins are allowed for preview
    # handoff, but auth cookies stay SameSite=Lax (no third-party cookies).
    CSRF_TRUSTED_ORIGINS=list(dict.fromkeys([SITE_URL,API_BASE_URL,*CSRF_TRUSTED_ORIGINS]))
    CORS_ALLOWED_ORIGINS=list(dict.fromkeys([SITE_URL,*CORS_ALLOWED_ORIGINS]))
    if not all(validate_origin(v) for v in CSRF_TRUSTED_ORIGINS+CORS_ALLOWED_ORIGINS):
        raise ImproperlyConfigured("QA origins must be explicit HTTPS origins.")
CORS_ALLOW_CREDENTIALS=True
CORS_URLS_REGEX=r"^/api/"
CORS_ALLOW_ALL_ORIGINS=False
SECURE_SSL_REDIRECT=SECURE_HOSTED and not QA_LOCAL_LOOPBACK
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
    "DEFAULT_THROTTLE_RATES":{"anon":"120/min","user":"300/min","login":"10/min","inquiry":"5/hour","upload":"20/hour"},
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
if QA_MODE:
    if MIVAN_INQUIRY_RECIPIENTS:
        raise ImproperlyConfigured("QA cannot send inquiry notification email.")
    EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"
MIVAN_CLAMAV_COMMAND=os.getenv("MIVAN_CLAMAV_COMMAND","")
MIVAN_REQUIRE_SCAN=PRODUCTION or boolean("MIVAN_REQUIRE_SCAN",False)
if PRODUCTION and not MIVAN_CLAMAV_COMMAND and MIVAN_REQUIRE_SCAN:
    raise ImproperlyConfigured("Production requires an approved malware scanner command.")
