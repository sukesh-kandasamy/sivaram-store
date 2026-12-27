"""Settings for the Sivaram Store online shop.

Secrets and environment-specific values come from a .env file (see .env.example).
"""
import os
from pathlib import Path

import dj_database_url
from django.apps import apps
from django.templatetags.static import static
from django.urls import reverse
from django.utils.functional import lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


# Admin menu links, worked out when a page is shown. Vercel's build prints all settings before Django
# has loaded, when addresses can't be looked up yet: it gets the plain name instead of an error.
admin_link = lazy(lambda name: reverse(name) if apps.ready else name, str)


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = env_bool("DEBUG", False)
SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise RuntimeError("SECRET_KEY must be set in .env when DEBUG is off.")

ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
# On Render the site's own address (e.g. sivaram-store.onrender.com) is given here automatically
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")
# The same on Vercel (vercel.json): the site's address, plus this deployment's and branch's own addresses
ON_VERCEL = bool(os.getenv("VERCEL"))
if ON_VERCEL:
    for _name in ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL", "VERCEL_BRANCH_URL"):
        _host = os.getenv(_name, "").strip()
        if _host and _host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_host)
            CSRF_TRUSTED_ORIGINS.append(f"https://{_host}")

INSTALLED_APPS = [
    "unfold",  # modern admin theme; must come before django.contrib.admin
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "catalog",
    "accounts",
    "orders",
]

AUTHENTICATION_BACKENDS = ["accounts.backends.PhoneOrEmailBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:home"
LOGOUT_REDIRECT_URL = "catalog:home"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "config.middleware.ShopLanguageMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.ShopNotFoundMiddleware",  # keep last: shop 404 page while DEBUG is on
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "catalog.context_processors.store",
                "orders.context_processors.cart",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL, from DATABASE_URL in .env, e.g.
#   postgresql://USER:PASSWORD@HOST:5432/DBNAME   (add ?sslmode=require for hosted databases)
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL must be set in .env (see .env.example).")
DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=600, conn_health_checks=True)}
if ON_VERCEL:
    # Many short-lived copies of the app run there: don't hold connections open, and use Neon's pooled
    # address (host with "-pooler"), which can't keep a cursor open between queries
    DATABASES["default"].update(CONN_MAX_AGE=0, DISABLE_SERVER_SIDE_CURSORS=True)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"  # English is the default; customers can switch to Tamil from the header
LANGUAGES = [("en", "English"), ("ta", "தமிழ்")]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_NAME = "lang"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Product and category photos: on Cloudinary when CLOUDINARY_URL is set (live site, whose own
# disk is wiped on every deploy), otherwise in the media/ folder on this PC.
CLOUDINARY_URL = os.getenv("CLOUDINARY_URL", "").strip()

# "Sign in with Google" for customers: the OAuth client ID from Google Cloud Console
# (APIs & Services > Credentials). Leave empty to hide the Google button.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
# Google's sign-in popup needs to talk back to this page.
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin-allow-popups"

# Order updates on customers' phones/computers even when the store isn't open (Web Push).
# Make a key pair with: python manage.py make_push_keys. Leave empty to turn push alerts off.
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
# Who push services can contact about these alerts: the site's address or a mailto: address
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "").strip() or "https://sivaram-store.onrender.com"
STORAGES = {
    "default": {"BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage"
                if CLOUDINARY_URL else "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Production hardening (active only when DEBUG is off)
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "0"))
    SECURE_CONTENT_TYPE_NOSNIFF = True

# Errors go to the console, so they show in the host's logs (Render: the Logs tab)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}

# Store details shown on the website
STORE_NAME = os.getenv("STORE_NAME", "Sivaram Store")
STORE_TAGLINE = os.getenv("STORE_TAGLINE", "Rice, dhal and daily groceries, delivered to your door")
STORE_PHONE = os.getenv("STORE_PHONE", "")
STORE_EMAIL = os.getenv("STORE_EMAIL", "")
STORE_ADDRESS = os.getenv("STORE_ADDRESS", "")
# Map pin as "latitude,longitude" (Google Maps: right-click the shop, click the numbers to copy them).
# Default: Sri Bala Vinayagar Temple, Vilathikulam, opposite the shop. Set it empty to hide the map.
STORE_LOCATION = os.getenv("STORE_LOCATION", "9.1327732,78.1668264").replace(" ", "")

# Admin panel theme (django-unfold) - green to match the storefront
def environment_badge(request):
    """Small label next to the shop name in the management panel."""
    return ["On this PC (test)", "warning"] if DEBUG else ["Live shop", "success"]


def admin_orders_script(request):
    """Live new-order alerts for the admin panel (static/js/admin-orders.js).

    The script finds its data URL in ?feed=, and ?v= changes when the file changes so
    browsers pick up a new copy."""
    from django.urls import reverse
    from urllib.parse import quote

    path = BASE_DIR / "static" / "js" / "admin-orders.js"
    version = int(path.stat().st_mtime) if path.exists() else 0
    return f'{static("js/admin-orders.js")}?feed={quote(reverse("admin:orders_order_live"))}&v={version}'


UNFOLD = {
    "SITE_TITLE": STORE_NAME,
    "SITE_HEADER": STORE_NAME,
    "SITE_SUBHEADER": "Store management",
    "SITE_URL": "/",
    "SITE_ICON": lambda request: static("img/logo-mark.svg"),
    "THEME": "light",
    "BORDER_RADIUS": "10px",
    "DASHBOARD_CALLBACK": "orders.dashboard.dashboard_callback",
    "ENVIRONMENT": "config.settings.environment_badge",
    "STYLES": [lambda request: f'{static("css/admin.css")}?v={int((BASE_DIR / "static" / "css" / "admin.css").stat().st_mtime)}'],
    "SCRIPTS": [admin_orders_script, lambda request: f'{static("js/admin-tools.js")}?v={int((BASE_DIR / "static" / "js" / "admin-tools.js").stat().st_mtime)}'],
    "LOGIN": {"image": lambda request: static("img/hero.jpg")},
    "SITE_FAVICONS": [{"rel": "icon", "type": "image/svg+xml", "href": lambda request: static("img/favicon.svg")}],
    "COLORS": {
        "primary": {  # terracotta, the same as the shop (tailwind/input.css)
            "50": "#fdf4ef", "100": "#fbe5d9", "200": "#f6c8b0", "300": "#eea37f", "400": "#e2784f", "500": "#d4623a",
            "600": "#c2532b", "700": "#a2421f", "800": "#83361d", "900": "#6b2e1b", "950": "#3a150b",
        },
    },
    "SIDEBAR": {
        "show_search": False,  # the menu is short; templates/unfold/helpers/navigation.html draws it
        "show_all_applications": False,
        "navigation": [  # who sees which item: orders/roles.py
            {
                "title": "Daily work",
                "items": [
                    {"title": "Dashboard", "icon": "dashboard", "link": admin_link("admin:index")},
                    {"title": "Orders", "icon": "receipt_long", "link": admin_link("admin:orders_order_changelist"),
                     "badge": "orders.admin.new_orders_badge", "permission": "orders.roles.orders_menu",
                     "active": lambda request: request.path.startswith("/admin/orders/order/")
                     and not request.path.endswith(("/schedule/", "/sales/"))},
                    {"title": "Delivery schedule", "icon": "calendar_month", "link": admin_link("admin:orders_order_schedule"),
                     "permission": "orders.roles.orders_menu"},
                    {"title": "Stock", "icon": "inventory", "link": admin_link("admin:catalog_product_stock"),
                     "permission": "orders.roles.stock_menu"},
                    {"title": "Today's prices", "icon": "sell", "link": admin_link("admin:catalog_product_prices"),
                     "permission": "orders.roles.products_menu"},
                ],
            },
            {
                "title": "Shop",
                "items": [
                    {"title": "Products", "icon": "inventory_2", "link": admin_link("admin:catalog_product_changelist"),
                     "permission": "orders.roles.products_menu",
                     "active": lambda request: request.path.startswith("/admin/catalog/product/")
                     and not request.path.endswith(("/stock/", "/prices/"))},
                    {"title": "Categories", "icon": "category", "link": admin_link("admin:catalog_category_changelist"),
                     "permission": "orders.roles.categories_menu"},
                    {"title": "Customers", "icon": "group", "link": admin_link("admin:accounts_profile_changelist"),
                     "permission": "orders.roles.customers_menu"},
                ],
            },
            {
                "title": "Owner",
                "items": [
                    {"title": "Sales report", "icon": "bar_chart", "link": admin_link("admin:orders_order_sales"),
                     "permission": "orders.roles.can_see_sales"},
                    {"title": "Store settings", "icon": "tune", "link": admin_link("admin:orders_storesettings_changelist"),
                     "permission": "orders.roles.settings_menu"},
                    {"title": "Staff logins", "icon": "badge", "link": admin_link("admin:auth_user_changelist"),
                     "permission": "orders.roles.owner_menu"},
                ],
            },
        ],
    },
}

# Today's prices > All sends two fields for every product size, more than Django's limit of 1000.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000
