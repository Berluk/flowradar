"""
base.py — Shared Django settings for FlowRadar.

Environment-specific overrides live in:
  development.py  (DEBUG=True, local PostgreSQL)
  production.py   (DEBUG=False, HTTPS, strict security)

All sensitive values are read from .env via django-environ.
"""

from datetime import timedelta
from pathlib import Path

import environ

# ── Paths ─────────────────────────────────────────────────────────────────────
# BASE_DIR = repo root (flowradar/)
# settings/ is 3 levels deep: flowradar/settings/base.py
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# ── Environment ───────────────────────────────────────────────────────────────
env = environ.Env(
    DEBUG=(bool, False),
    SECRET_KEY=(str, ""),
    ALLOWED_HOSTS=(list, []),
    DATABASE_URL=(str, ""),
    CORS_ALLOWED_ORIGINS=(list, ["http://localhost:5173", "http://localhost:3000"]),
)
environ.Env.read_env(BASE_DIR / ".env")

# ── Security ──────────────────────────────────────────────────────────────────
SECRET_KEY = env("SECRET_KEY")
ALLOWED_HOSTS: list[str] = env.list("ALLOWED_HOSTS", default=[])  # type: ignore[arg-type]

# ── Application definition ────────────────────────────────────────────────────
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",  # required by allauth
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "corsheaders",
    "whitenoise.runserver_nostatic",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
]

LOCAL_APPS = [
    "apps.accounts",
    "apps.analysis",
    "apps.lake",
    "apps.market",
    "apps.ai",
    "apps.oi_swing",
    "apps.assistant",
    "apps.watchlist",
    "apps.margin",
    "apps.earnings",
    "apps.crypto",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# ── Middleware ────────────────────────────────────────────────────────────────
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serve static + chart files
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",  # required by allauth 65+
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# ── URL / ASGI ────────────────────────────────────────────────────────────────
ROOT_URLCONF = "flowradar.urls"
ASGI_APPLICATION = "flowradar.asgi.application"
WSGI_APPLICATION = "flowradar.wsgi.application"

# ── Templates ─────────────────────────────────────────────────────────────────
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

# ── Database ──────────────────────────────────────────────────────────────────
# Configured in development.py / production.py via DATABASE_URL

# ── Custom User Model ─────────────────────────────────────────────────────────
# ⚠️ Must be set BEFORE the first migration — cannot change after without DB reset
AUTH_USER_MODEL = "accounts.User"

# ── Authentication backends ───────────────────────────────────────────────────
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# ── Sites framework (required by allauth) ─────────────────────────────────────
SITE_ID = 1

# ── django-allauth ────────────────────────────────────────────────────────────
# allauth 65+ API (replaces deprecated ACCOUNT_EMAIL_REQUIRED / ACCOUNT_AUTHENTICATION_METHOD)
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "none"  # overridden to "mandatory" in production.py

# ── djangorestframework-simplejwt ─────────────────────────────────────────────
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=365),  # user stays logged in until explicit logout
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": False,  # enable in Phase 4 when blacklist app is added
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# ── Password validation ───────────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ── Internationalisation ──────────────────────────────────────────────────────
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ── Static files (CSS, JS, admin) ─────────────────────────────────────────────
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# WhiteNoise — serve chart images as "static" under /api/charts/
# Charts are generated into these directories by whale_pool_feed.py
STATICFILES_DIRS: list[Path] = []

# ── Media (chart images served at runtime) ────────────────────────────────────
# Chart files are large; served via WhiteNoise from repo root subdirectories.
# Mapping: URL prefix → filesystem path (used in urls.py for dev serving)
CHARTS_DIR = {
    "main": BASE_DIR / "charts_whale",
    "beta": BASE_DIR / "charts_whale_beta",
}

# ── Parquet lake paths (framework-agnostic core uses these) ───────────────────────
LAKE_MAIN = BASE_DIR / "whale_pool_lake.parquet"
LAKE_BETA = BASE_DIR / "whale_pool_lake_beta.parquet"
DARK_POOL_FEED_DIR = BASE_DIR / "dark_pool_feed"

# ── Django REST Framework ──────────────────────────────────────────────────────
REST_FRAMEWORK: dict = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
    # JWT authentication enabled — individual views override permission_classes as needed
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    # AllowAny by default — existing FastAPI-era endpoints are not yet auth-gated.
    # Phase 3 will add IsAuthenticated per-view as endpoints move to Django.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
}

# ── CORS ───────────────────────────────────────────────────────────────────────
# Same origins as current FastAPI CORSMiddleware — Vue dev server
CORS_ALLOWED_ORIGINS: list[str] = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=["http://localhost:5173", "http://localhost:3000"],  # type: ignore[arg-type]
)
CORS_ALLOW_CREDENTIALS = True

# ── File uploads ─────────────────────────────────────────────────────────────
# Dark pool CSVs can exceed Django's 2.5 MB default — raise limit to 50 MB.
DATA_UPLOAD_MAX_MEMORY_SIZE = 50 * 1024 * 1024  # 50 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 50 * 1024 * 1024  # 50 MB

# ── Primary key type ──────────────────────────────────────────────────────────
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── Anthropic API ─────────────────────────────────────────────────────────────
# Used by services/portfolio_assistant_service.py — Portfolio AI assistant
# Read at call-site via os.getenv("ANTHROPIC_API_KEY") — not exposed in code
ANTHROPIC_API_KEY: str = env("ANTHROPIC_API_KEY", default="")
