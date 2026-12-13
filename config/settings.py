"""Django settings for the fuel route planner.

All environment-specific values come from environment variables (see
.env.example). Defaults are safe for local development only.
"""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")  # optional; ignored if missing

# --- Core -------------------------------------------------------------------
DEBUG = env.bool("DJANGO_DEBUG", default=False)

# The development default is public, so it is accepted only with DEBUG on.
DEV_SECRET_KEY = "dev-insecure-change-me"
SECRET_KEY = env("DJANGO_SECRET_KEY", default="") or DEV_SECRET_KEY
if not DEBUG and (SECRET_KEY in {DEV_SECRET_KEY, "change-me"} or len(SECRET_KEY) < 32):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be a random value of at least 32 characters when "
        "DJANGO_DEBUG is false. Generate one with: "
        'python -c "import secrets; print(secrets.token_urlsafe(50))"'
    )

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# --- HTTPS (deployment) -----------------------------------------------------
# Off by default: the production-like stack serves plain HTTP on localhost.
# Behind a proxy that terminates TLS (a load balancer, a PaaS router), trust
# its X-Forwarded-Proto header, so request.is_secure() and absolute URLs
# (map_url) use https. Only set this when that proxy always sets the header.
if env.bool("DJANGO_BEHIND_TLS_PROXY", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Served over HTTPS only: redirect HTTP, keep cookies off plain HTTP and
# send HSTS. HSTS is remembered by browsers, so its lifetime starts short.
if env.bool("DJANGO_HTTPS_ONLY", default=False):
    SECURE_SSL_REDIRECT = True
    # The container healthcheck calls the app directly over HTTP.
    SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env.int("DJANGO_HSTS_SECONDS", default=3600)
    # HSTS for subdomains and the browsers' preload list are for the
    # domain's owner to decide: both reach beyond this app and are hard to
    # undo. They stay off, so their deploy-check warnings are silenced.
    SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "rest_framework",
    "drf_spectacular",
    "stations",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Sends no policy by default; views set theirs with csp_override.
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # After WhiteNoise, so static files are not logged.
    "config.middleware.RequestLogMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database (PostGIS) -----------------------------------------------------
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgis://fuel:fuel-local-only@localhost:5433/fuel",
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = 60
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Cache ------------------------------------------------------------------
# Database cache by default: shared by all gunicorn workers, no extra service.
CACHES = {"default": env.cache("CACHE_URL", default="dbcache://django_cache")}
# Django keeps 300 entries by default, then drops a third of them: room for
# every client's throttle counts beside the cached geocodes and routes.
CACHES["default"].setdefault("OPTIONS", {}).setdefault("MAX_ENTRIES", 100_000)

# --- Auth / i18n / static ---------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# --- Django REST Framework / OpenAPI ----------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # The API is public: no logins, so no session or basic authentication
    # (and no CSRF check on POST), and the schema asks for none.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "EXCEPTION_HANDLER": "routing.exceptions.api_exception_handler",
    # Proxies in front of the app that append to X-Forwarded-For. 0 uses
    # the connecting address: otherwise a client could pick its own
    # address in that header and dodge the planning limits.
    "NUM_PROXIES": env.int("DJANGO_NUM_PROXIES", default=0),
}

# Trip plans per client address, the API and the map page together
# (routing/throttling.py): each may spend geocoding and routing quota.
PLAN_THROTTLE_RATES = {
    "plan_burst": env("PLAN_THROTTLE_BURST", default="20/min"),
    "plan_daily": env("PLAN_THROTTLE_DAILY", default="500/day"),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fuel Route Planner API",
    "DESCRIPTION": "Cheapest fuel stops along a US driving route.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- Logging ----------------------------------------------------------------
# JSON lines for log collectors by default; LOG_FORMAT=plain for reading.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "config.logging.JsonFormatter"},
        "plain": {
            "()": "config.logging.PlainFormatter",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": env.str("LOG_FORMAT", default="json"),
        }
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    # httpx logs every provider call at INFO; routing.clients.http already
    # logs each one with its provider, status and time.
    "loggers": {
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
    },
}

# --- Application settings ---------------------------------------------------
# OpenRouteService is used when a key is set; otherwise the public OSRM server.
ORS_API_KEY = env("ORS_API_KEY", default="")
# api.openrouteservice.org was retired on 2026-11-24 (410 Gone) in favour of
# HeiGIT's unified API host.
ORS_BASE_URL = env("ORS_BASE_URL", default="https://api.heigit.org/openrouteservice")
# ORS geocoding (Pelias) is not under that prefix on the new host.
ORS_GEOCODE_URL = env("ORS_GEOCODE_URL", default="https://api.heigit.org/pelias/v1")
OSRM_BASE_URL = env("OSRM_BASE_URL", default="https://router.project-osrm.org")

FUEL_PLANNER = {
    "RANGE_MILES": 500,
    "MPG": 10,
    "ORIGIN_SNAP_MILES": 25,
    "DEFAULT_MAX_DETOUR_MILES": 5,
    "MAX_DETOUR_MILES_LIMIT": 25,
    "SEGMENT_MILES": 50,
}
