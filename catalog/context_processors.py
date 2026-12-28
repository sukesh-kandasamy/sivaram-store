import json

from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.functional import SimpleLazyObject
from django.urls import reverse
from django.utils.translation import gettext as _, gettext_lazy, pgettext_lazy

from .models import Category
from .policies import POLICIES

ACCOUNT_VIEWS = ["accounts:home", "accounts:profile", "accounts:password", "accounts:addresses",
                 "accounts:address_add", "accounts:address_edit", "accounts:login", "accounts:signup",
                 "accounts:google_finish", "accounts:delete",
                 "orders:list", "orders:detail"]


# Soft background tones for category tiles (cycled in order)
TONES = ["#e9f7ef", "#fff4d6", "#fde8e4", "#e6f1fd", "#f1ebfd", "#fde9f3", "#ffeedd", "#e8ecfd"]

# The shop's default tagline is translated; a tagline set through STORE_TAGLINE is shown as typed.
DEFAULT_TAGLINE = "Rice, dhal and daily groceries, delivered to your door"
TAGLINE = gettext_lazy("Rice, dhal and daily groceries, delivered to your door")

# Words typed one by one in the search box hint ("Search for “idly rice”")
SEARCH_HINT_WORDS = [
    pgettext_lazy("search hint", "idly rice"),
    pgettext_lazy("search hint", "toor dhal"),
    pgettext_lazy("search hint", "basmati rice"),
    pgettext_lazy("search hint", "sunflower oil"),
    pgettext_lazy("search hint", "chilli powder"),
    pgettext_lazy("search hint", "boost"),
    pgettext_lazy("search hint", "hamam soap"),
]

# Text used by static/js/store.js (rendered in base.html with json_script as #i18n-js).
# {n}, {q} are filled in by the script.
JS_TEXT = {
    "item": gettext_lazy("{n} item"),
    "items": gettext_lazy("{n} items"),
    "my_cart": gettext_lazy("My cart"),
    "show_password": gettext_lazy("Show password"),
    "hide_password": gettext_lazy("Hide password"),
    "search_hint": gettext_lazy("Search for “{w}”"),
    "popular": gettext_lazy("Popular right now"),
    "in_categories": gettext_lazy("in Categories"),
    "out_of_stock": gettext_lazy("out of stock"),
    "see_all_results": gettext_lazy("See all results for “{q}”"),
    "no_matches": gettext_lazy("No matches for “{q}” yet."),
    "link_copied": gettext_lazy("Link copied"),
    "pw_fix": gettext_lazy("Please fix this:"),
    "pw_must": gettext_lazy("Your password must:"),
    "pw_too_weak": gettext_lazy("Too weak"),
    "pw_okay": gettext_lazy("Okay"),
    "pw_good": gettext_lazy("Good"),
    "pw_strong": gettext_lazy("Strong"),
    "pw_match": gettext_lazy("✓ Passwords match"),
    "pw_no_match": gettext_lazy("Passwords don't match yet"),
}


def _when_label(dt):
    local = timezone.localtime(dt)
    today = timezone.localdate()
    if local.date() == today:
        day = _("Today")
    elif (local.date() - today).days == 1:
        day = _("Tomorrow")
    else:
        day = date_format(local, "D j M")  # weekday and month names follow the shop's language
    return f"{day}, {local.strftime('%I:%M %p').lstrip('0')}"


def _delivery(request):
    """What the header promises: earliest slot and where it's going."""
    from orders.models import StoreSettings
    s = StoreSettings.get()
    info = {"open": s.accepting_orders, "earliest": _when_label(s.earliest_slot()),
            "to_label": _("Within 5 km of the shop"), "to_short": "", "has_address": False}
    if request.user.is_authenticated:
        a = request.user.addresses.order_by("-is_default", "-pk").first()
        if a:
            info.update(to_label=f"{a.get_label_display()} · {a.street or a.house}, {a.pincode}",
                        to_short=a.get_label_display(), has_address=True)
    return info


def _search_hint():
    words = [str(w) for w in SEARCH_HINT_WORDS]
    pattern = str(JS_TEXT["search_hint"])
    return {"pattern": pattern, "words": json.dumps(words, ensure_ascii=False),
            "placeholder": pattern.replace("{w}", words[0])}


def store(request):
    tagline = TAGLINE if settings.STORE_TAGLINE == DEFAULT_TAGLINE else settings.STORE_TAGLINE
    return {
        "delivery": SimpleLazyObject(lambda: _delivery(request)),
        "tones": TONES,
        "store": {
            "name": settings.STORE_NAME,
            # wordmark: last word in brand green ("Sivaram" + "Store")
            "name_first": settings.STORE_NAME.rsplit(" ", 1)[0] if " " in settings.STORE_NAME else settings.STORE_NAME,
            "name_last": settings.STORE_NAME.rsplit(" ", 1)[1] if " " in settings.STORE_NAME else "",
            "tagline": tagline,
            "phone": settings.STORE_PHONE,
            "email": settings.STORE_EMAIL,
            "address": settings.STORE_ADDRESS,
            "location": settings.STORE_LOCATION,  # "latitude,longitude" for the map
        },
        "nav_categories": Category.objects.filter(is_active=True),
        # (view names that highlight the tab, label, icon, link) for the phone bottom bar
        "bottom_nav": [
            (["catalog:home"], _("Home"), "home", reverse("catalog:home")),
            (["catalog:categories", "catalog:category", "catalog:products"], _("Shop"), "grid", reverse("catalog:categories")),
            (["orders:cart", "orders:checkout"], _("Cart"), "bag", reverse("orders:cart")),
            (ACCOUNT_VIEWS, _("Account"), "user", reverse("accounts:home")),
        ],
        "policy_links": [(slug, p[1]) for slug, p in POLICIES.items()],  # footer
        "js_text": JS_TEXT,
        # Public key for phone/desktop order alerts; empty when they're switched off (orders/push.py)
        "push_key": settings.VAPID_PUBLIC_KEY if settings.VAPID_PRIVATE_KEY else "",
        "search_hint": SimpleLazyObject(_search_hint),
    }
