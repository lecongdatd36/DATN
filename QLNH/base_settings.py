"""Cấu hình nền tảng QLNH; các app nghiệp vụ được thêm theo từng giai đoạn."""

import os
from ipaddress import ip_network
from pathlib import Path
from django.contrib.messages import constants as message_constants
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Render uses hosting variables only; local development keeps its .env behavior.
IS_RENDER = os.environ.get("RENDER", "").strip().lower() == "true"
if not IS_RENDER:
    load_dotenv(BASE_DIR / ".env", override=True, encoding="utf-8")


def required_env(name):
    value = os.environ.get(name)
    if not value or not value.strip():
        raise ImproperlyConfigured(f"Thiếu {name}. Hãy cấu hình biến môi trường hoặc file .env local.")
    return value


def positive_int_env(name, default):
    raw_value = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} phải là số nguyên dương.") from exc
    if value <= 0:
        raise ImproperlyConfigured(f"{name} phải là số nguyên dương.")
    return value


def bool_env(name, default):
    value = os.environ.get(name, str(default)).strip().lower()
    if value not in {"true", "false", "1", "0"}:
        raise ImproperlyConfigured(f"{name} phải là True hoặc False.")
    return value in {"true", "1"}


SECRET_KEY = required_env("SECRET_KEY")
debug_value = os.environ.get("DEBUG", "False").strip().lower()
if debug_value not in {"true", "false", "1", "0"}:
    raise ImproperlyConfigured("DEBUG phải là True, False, 1 hoặc 0.")
DEBUG = debug_value in {"true", "1"}
SESSION_COOKIE_SECURE = bool_env("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = bool_env("CSRF_COOKIE_SECURE", not DEBUG)
SECURE_SSL_REDIRECT = bool_env("SECURE_SSL_REDIRECT", not DEBUG)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0" if DEBUG else "3600"))
if SECURE_HSTS_SECONDS < 0:
    raise ImproperlyConfigured("SECURE_HSTS_SECONDS không được âm.")
SECURE_HSTS_INCLUDE_SUBDOMAINS = bool_env("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = False
CASH_SHIFT_REQUIRED = bool_env("CASH_SHIFT_REQUIRED", False)
SECURITY_RATE_LIMIT_ENABLED = bool_env("SECURITY_RATE_LIMIT_ENABLED", True)
LOGIN_ACCOUNT_ATTEMPTS = positive_int_env("LOGIN_ACCOUNT_ATTEMPTS", 10)
LOGIN_IP_ATTEMPTS = positive_int_env("LOGIN_IP_ATTEMPTS", 120)
PUBLIC_BOOKING_ATTEMPTS = positive_int_env("PUBLIC_BOOKING_ATTEMPTS", 20)
PUBLIC_LOOKUP_ATTEMPTS = positive_int_env("PUBLIC_LOOKUP_ATTEMPTS", 30)
TRUSTED_PROXY_CIDRS = [item.strip() for item in os.environ.get("TRUSTED_PROXY_CIDRS", "").split(",") if item.strip()]
try:
    for proxy_network in TRUSTED_PROXY_CIDRS:
        ip_network(proxy_network)
except ValueError as error:
    raise ImproperlyConfigured("TRUSTED_PROXY_CIDRS phải là danh sách mạng CIDR hợp lệ.") from error
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
    if host.strip()
]
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
# Gunicorn/Render terminate HTTPS before forwarding the request to Django.  Without
# this header Django sees an HTTP request and rejects same-origin QR POSTs coming
# from an HTTPS phone browser during CSRF origin validation.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CSRF_TRUSTED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
if RENDER_EXTERNAL_URL and RENDER_EXTERNAL_URL not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append(RENDER_EXTERNAL_URL)
# Optional canonical address embedded in printed table QR codes.  It is useful
# in local/LAN operation where the staff browser itself may use localhost.
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/") or RENDER_EXTERNAL_URL

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts.apps.AccountsConfig",
    "apps.employees.apps.EmployeesConfig",
    "apps.workforce.apps.WorkforceConfig",
    "apps.customers.apps.CustomersConfig",
    "apps.seating.apps.SeatingConfig",
    "apps.bookings.apps.BookingsConfig",
    "apps.reservations.apps.ReservationsConfig",
    "apps.menu.apps.MenuConfig",
    "apps.orders.apps.OrdersConfig",
    "apps.inventory.apps.InventoryConfig",
    "apps.reports.apps.ReportsConfig",
    "cloudinary",
    "cloudinary_storage",
    "apps.customer_portal.apps.CustomerPortalConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware", # deploy
    "django.middleware.gzip.GZipMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.middleware.RequestTimingMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.rate_limits.PublicRateLimitMiddleware",
]

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "qlnh-runtime-cache",
    }
}
# Giữ bản bền vững trong DB nhưng đọc phiên lặp lại từ RAM để thao tác webapp nhanh hơn.
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
MESSAGE_STORAGE = "django.contrib.messages.storage.fallback.FallbackStorage"
MESSAGE_TAGS = {message_constants.ERROR: "danger"}

# Ngưỡng vận hành có thể chỉnh trực tiếp bằng biến môi trường trên Render.
SLOW_REQUEST_THRESHOLD_MS = positive_int_env("SLOW_REQUEST_THRESHOLD_MS", 750)
KITCHEN_PENDING_SLA_MINUTES = positive_int_env("KITCHEN_PENDING_SLA_MINUTES", 8)
KITCHEN_COOKING_SLA_MINUTES = positive_int_env("KITCHEN_COOKING_SLA_MINUTES", 15)
KITCHEN_READY_SLA_MINUTES = positive_int_env("KITCHEN_READY_SLA_MINUTES", 5)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        # Production errors must reach container logs even with DEBUG=False.
        # Django's default console handler only emits while DEBUG is enabled.
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
        "qlnh.performance": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        }
    },
}

ROOT_URLCONF = "QLNH.urls"
ATTENDANCE_MODEL_ROOT = Path(os.environ.get("ATTENDANCE_MODEL_ROOT", str(BASE_DIR / "artifacts/attendance/models")))
# Initial trial thresholds; calibrate with enrolled employees before real operation.
try:
    ATTENDANCE_FACE_THRESHOLD = float(os.environ.get("ATTENDANCE_FACE_THRESHOLD", "0.45"))
    ATTENDANCE_FACE_MARGIN = float(os.environ.get("ATTENDANCE_FACE_MARGIN", "0.06"))
except ValueError as error:
    raise ImproperlyConfigured("Ngưỡng nhận diện khuôn mặt phải là số.") from error
if not 0.3 <= ATTENDANCE_FACE_THRESHOLD <= 0.95 or not 0.01 <= ATTENDANCE_FACE_MARGIN <= 0.3:
    raise ImproperlyConfigured("Ngưỡng nhận diện hoặc khoảng cách phân biệt không hợp lệ.")
APRIORI_MODEL_PATH = Path(os.environ.get("APRIORI_MODEL_PATH", str(BASE_DIR / "fixtures/ai/apriori_model.json")))
APRIORI_QUALITY_GATE_ENABLED = bool_env("APRIORI_QUALITY_GATE_ENABLED", True)
APRIORI_MIN_TRAIN_BASKETS = positive_int_env("APRIORI_MIN_TRAIN_BASKETS", 100)
APRIORI_MIN_EVALUATION_BASKETS = positive_int_env("APRIORI_MIN_EVALUATION_BASKETS", 30)

# Public homepage chat. Keys remain on the server; never expose this configuration
# through a template context processor or log it.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite"
CHATBOT_PROVIDER = os.environ.get("CHATBOT_PROVIDER", "gemini").strip().lower() or "gemini"
if CHATBOT_PROVIDER not in {"groq", "gemini"}:
    raise ImproperlyConfigured("CHATBOT_PROVIDER must be groq or gemini.")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "").strip() or "qwen/qwen3.8-27b"
CHATBOT_TIMEOUT_SECONDS = positive_int_env("CHATBOT_TIMEOUT_SECONDS", 20)
CHATBOT_MAX_OUTPUT_TOKENS = min(positive_int_env("CHATBOT_MAX_OUTPUT_TOKENS", 1000), 1200)
CHATBOT_MAX_TURNS = min(positive_int_env("CHATBOT_MAX_TURNS", 12), 20)
CHATBOT_CONTEXT_CHARS = min(positive_int_env("CHATBOT_CONTEXT_CHARS", 24000), 40000)
CHATBOT_SESSION_RPM = positive_int_env("CHATBOT_SESSION_RPM", 4)
CHATBOT_IP_RPM = positive_int_env("CHATBOT_IP_RPM", 8)
CHATBOT_GLOBAL_RPM = positive_int_env("CHATBOT_GLOBAL_RPM", 10)
CHATBOT_GLOBAL_RPD = positive_int_env("CHATBOT_GLOBAL_RPD", 100)
# A shared DB cache works across Windows/Linux web processes. Bootstrap using
# manage.py createcachetable qlnh_chatbot_cache. No business models/migrations change.
CACHES["chatbot"] = {
    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
    "LOCATION": "qlnh_chatbot_cache",
    "TIMEOUT": 7200,
    "OPTIONS": {"MAX_ENTRIES": 1000000},
}
RESTAURANT_PUBLIC_INFO = {
    "name": "CƠM QUÊ",
    "address": os.environ.get("RESTAURANT_ADDRESS", "").strip()[:500],
    "opening_hours": os.environ.get("RESTAURANT_OPENING_HOURS", "").strip()[:500],
    "phone": os.environ.get("RESTAURANT_PHONE", "").strip()[:100],
    "email": os.environ.get("RESTAURANT_EMAIL", "").strip()[:200],
    "policy": os.environ.get("RESTAURANT_PUBLIC_POLICY", "").strip()[:1000],
}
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
                "core.context_processors.access_policy",
                "apps.customer_portal.chatbot_data.public_restaurant",
            ],
        },
    },
]
WSGI_APPLICATION = "QLNH.wsgi.application"
ASGI_APPLICATION = "QLNH.asgi.application"

# Custom User được khai báo trước migration đầu tiên của dự án.
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:workspace"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "vi"
LANGUAGES = [("vi", "Tiếng Việt"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Ho_Chi_Minh"

# Offline daily order forecasts; each source has its own publication pointer.
ORDER_FORECAST_ROOT = Path(os.environ.get("ORDER_FORECAST_ROOT", str(BASE_DIR / "artifacts/ai/forecast")))
ORDER_FORECAST_STORAGE = os.environ.get("ORDER_FORECAST_STORAGE", "database" if IS_RENDER else "files")
if ORDER_FORECAST_STORAGE not in {"files", "database"}:
    raise ImproperlyConfigured("ORDER_FORECAST_STORAGE must be files or database.")
ORDER_FORECAST_SOURCE = os.environ.get("ORDER_FORECAST_SOURCE", "bootstrap_live" if IS_RENDER else "mo_phong")
if ORDER_FORECAST_SOURCE not in {"mo_phong", "application_export", "bootstrap_live"}:
    raise ImproperlyConfigured("ORDER_FORECAST_SOURCE must be mo_phong, application_export or bootstrap_live.")
ORDER_FORECAST_OBSERVED_FROM = os.environ.get("ORDER_FORECAST_OBSERVED_FROM", "").strip()
ORDER_FORECAST_SEED_CSV = Path(os.environ.get("ORDER_FORECAST_SEED_CSV", str(BASE_DIR / "daily_orders.csv")))
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
# ẢNH TRÊN CLOUDINARY
STORAGES = {
    "default": {
        "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
    },
    "staticfiles": {
        # Development must serve the current source file instead of a possibly
        # stale collectstatic manifest. Production keeps immutable hashed assets.
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

# Cổng thanh toán VNPAY. Để trống hai mã định danh khi chỉ dùng tiền mặt/chuyển khoản tại quầy.
VNPAY_PAYMENT_URL = os.environ.get(
    "VNPAY_PAYMENT_URL", "https://sandbox.vnpayment.vn/paymentv2/vpcpay.html"
).strip()
VNPAY_TMN_CODE = os.environ.get("VNPAY_TMN_CODE", "").strip()
VNPAY_HASH_SECRET = os.environ.get("VNPAY_HASH_SECRET", "").strip()
VNPAY_RETURN_URL = os.environ.get("VNPAY_RETURN_URL", "").strip()

# ZaloPay v2 is deliberately restricted to Sandbox by the integration client.
ZALOPAY_APP_ID = os.environ.get("ZALOPAY_APP_ID", "").strip()
ZALOPAY_KEY1 = os.environ.get("ZALOPAY_KEY1", "").strip()
ZALOPAY_KEY2 = os.environ.get("ZALOPAY_KEY2", "").strip()
ZALOPAY_ENDPOINT = os.environ.get("ZALOPAY_ENDPOINT", "https://sb-openapi.zalopay.vn/v2/create").strip()
ZALOPAY_CALLBACK_URL = os.environ.get("ZALOPAY_CALLBACK_URL", "").strip()

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Direct bank transfers: enable only after the recipient's bank connection is live.
BANK_TRANSFER_ENABLED = os.environ.get('BANK_TRANSFER_ENABLED', '0') == '1'
BANK_TRANSFER_BANK_BIN = os.environ.get('BANK_TRANSFER_BANK_BIN', '').strip()
BANK_TRANSFER_BANK_NAME = os.environ.get('BANK_TRANSFER_BANK_NAME', '').strip()
BANK_TRANSFER_ACCOUNT_NUMBER = os.environ.get('BANK_TRANSFER_ACCOUNT_NUMBER', '').strip()
BANK_TRANSFER_ACCOUNT_NAME = os.environ.get('BANK_TRANSFER_ACCOUNT_NAME', '').strip()
BANK_TRANSFER_SUB_ACCOUNT = os.environ.get('BANK_TRANSFER_SUB_ACCOUNT', '').strip()
SEPAY_WEBHOOK_SECRET = os.environ.get('SEPAY_WEBHOOK_SECRET', '').strip()
