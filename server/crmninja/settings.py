"""CRM Ninja settings. Same building blocks as BillerBolt: Django 5.1, DRF, Postgres."""
from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-only-change-me")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "0.0.0.0"])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=["http://localhost:8000", "http://127.0.0.1:8000"])

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "core", "mail", "phone", "aicalls", "cal",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "crmninja.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "crmninja.wsgi.application"
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    # JIT compiling adds a tenth of a second or more to the lead filter queries (core/leadquery.py) and gains nothing here
    DATABASES["default"].setdefault("OPTIONS", {})["options"] = "-c jit=off"
AUTH_USER_MODEL = "core.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"
LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", default="America/Halifax")
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "UNAUTHENTICATED_USER": None,
}
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
PUBLIC_URL = env("PUBLIC_URL", default="http://localhost:8090")
EMAIL_JS = env("EMAIL_JS", default=str(BASE_DIR.parent / "email.js"))
APP_DIR = env("APP_DIR", default=str(BASE_DIR.parent))  # where index.html, email.js, admin.js, phone.js and vendor/ live
PHONE_SKIP_SIGNATURE = env.bool("PHONE_SKIP_SIGNATURE", default=False)
FRONTEND_INDEX = env("FRONTEND_INDEX", default=str(BASE_DIR.parent / "index.html"))
# AI calling: Mistral text-to-speech model, and where voice samples are cached
MISTRAL_TTS_MODEL = env("MISTRAL_TTS_MODEL", default="voxtral-mini-tts-3-0")
# ElevenLabs (when chosen instead of Mistral in Admin > AI calling): voice model and realtime speech-to-text model
ELEVENLABS_TTS_MODEL = env("ELEVENLABS_TTS_MODEL", default="eleven_flash_v2_5")
ELEVENLABS_STT_MODEL = env("ELEVENLABS_STT_MODEL", default="scribe_v2_realtime")
AI_MEDIA_DIR = env("AI_MEDIA_DIR", default=str(BASE_DIR / "media" / "ai"))
# Email attachments (template files and files added in Compose). The worker needs the same folder.
MAIL_FILES_DIR = env("MAIL_FILES_DIR", default=str(BASE_DIR / "media" / "mailfiles"))
# Where browsers reach the voiceai service for the practice page. Empty: the same address as the CRM
# (wss://<domain>/voice-ai/…, routed by Caddy). Local docker compose sets ws://localhost:8091.
VOICEAI_PUBLIC_WS = env("VOICEAI_PUBLIC_WS", default="")

# Behind HTTPS on a real server (set CRM_HTTPS=true, done by docker-compose.prod.yml)
if env.bool("CRM_HTTPS", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_CONTENT_TYPE_NOSNIFF = True
