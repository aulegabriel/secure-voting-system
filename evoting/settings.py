"""
Django settings for the Web-Based Online Voting System with Secure Authentication.

Configuration is read from environment variables (see .env.example) so the same
code runs on a laptop (SQLite + console email) and on a server (MySQL + SMTP).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default=False):
    return str(env(key, default)).lower() in ("1", "true", "yes", "on")


# Load a local .env file if present (simple KEY=VALUE lines, no extra package needed)
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    for line in _env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

SECRET_KEY = env("SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
# Render sets RENDER_EXTERNAL_HOSTNAME automatically (e.g. secure-voting-system.onrender.com)
if env("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(env("RENDER_EXTERNAL_HOSTNAME"))
    CSRF_TRUSTED_ORIGINS.append(f"https://{env('RENDER_EXTERNAL_HOSTNAME')}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "voting",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves static files in production
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "voting.middleware.NoCacheForAuthenticatedMiddleware",
]

ROOT_URLCONF = "evoting.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "voting.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "evoting.wsgi.application"

# ---------------------------------------------------------------- Database
# Priority: DATABASE_URL (e.g. Render Postgres) -> DB_ENGINE=mysql -> SQLite.
if env("DATABASE_URL"):
    import dj_database_url
    DATABASES = {"default": dj_database_url.parse(env("DATABASE_URL"), conn_max_age=600, ssl_require=not DEBUG)}
elif env("DB_ENGINE", "sqlite").lower() == "mysql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": env("DB_NAME", "evoting"),
            "USER": env("DB_USER", "root"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "127.0.0.1"),
            "PORT": env("DB_PORT", "3306"),
            "OPTIONS": {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            # Concurrency hardening: wait for locks instead of failing, take the write lock at the
            # start of each transaction, and use WAL so readers never block the writer.
            "OPTIONS": {
                "timeout": 20,
                "transaction_mode": "IMMEDIATE",
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            },
        }
    }

# ---------------------------------------------------------------- Auth
AUTH_USER_MODEL = "voting.User"
LOGIN_URL = "login"

# bcrypt first: new passwords (and OTPs) are hashed with bcrypt (Section 3.8, item 1)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------- OTP / login security
OTP_VALID_MINUTES = int(env("OTP_VALID_MINUTES", 5))        # Section 3.6.2: OTP expires after 5 minutes
OTP_MAX_ATTEMPTS = int(env("OTP_MAX_ATTEMPTS", 5))          # wrong codes allowed before a new OTP is required
OTP_RESEND_SECONDS = int(env("OTP_RESEND_SECONDS", 60))     # cooldown between OTP e-mails
LOGIN_MAX_FAILURES = int(env("LOGIN_MAX_FAILURES", 5))      # wrong passwords before temporary lockout
LOGIN_LOCKOUT_MINUTES = int(env("LOGIN_LOCKOUT_MINUTES", 15))

# ---------------------------------------------------------------- Sessions & cookies (Section 3.8, item 1)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 30 * 60              # 30-minute session
SESSION_SAVE_EVERY_REQUEST = True         # idle timeout rather than absolute timeout
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

# ---------------------------------------------------------------- E-mail (OTP delivery)
EMAIL_HOST = env("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(env("EMAIL_PORT", 587))
    EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
else:
    # No SMTP configured: OTP e-mails are printed in the terminal running the server.
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "E-Voting <no-reply@evoting.local>")

# Demo mode: also show the OTP on screen. Only for project defence/demo without
# internet or SMTP. Never switch on in a real election.
DEMO_SHOW_OTP = env_bool("DEMO_SHOW_OTP", False)

# Demo mode: every OTP is this fixed 6-digit code (e.g. 000000) instead of a random one.
# It still expires after OTP_VALID_MINUTES and works only once per login. Leave empty for a real election.
DEMO_FIXED_OTP = env("DEMO_FIXED_OTP", "").strip()
if DEMO_FIXED_OTP and not (len(DEMO_FIXED_OTP) == 6 and DEMO_FIXED_OTP.isdigit()):
    raise ValueError("DEMO_FIXED_OTP must be exactly 6 digits, e.g. 000000")

SITE_NAME = env("SITE_NAME", "SecureVote")
INSTITUTION_NAME = env("INSTITUTION_NAME", "Students' Union Election")

# ---------------------------------------------------------------- i18n / tz
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------- Static & media
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"voting.security": {"handlers": ["console"], "level": "INFO"}},
}
