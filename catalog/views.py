import json
from functools import lru_cache
from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import Http404, JsonResponse
from django.conf import settings
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy

from .models import Category, Product
from .packs import item_count, one_per_item, with_packs
from .policies import POLICIES, UPDATED
from .templatetags.shop import rupees

PAGE_SIZE = 24
SORTS = {
    "name": (gettext_lazy("Name A–Z"), ["name"]),
    "price_low": (gettext_lazy("Price: low to high"), ["price", "name"]),
    "price_high": (gettext_lazy("Price: high to low"), ["-price", "name"]),
    "newest": (gettext_lazy("Newest first"), ["-created_at"]),
}
PRICE_BUCKETS = {
    "u50": (gettext_lazy("Under ₹50"), Q(price__lt=50)),
    "50-100": ("₹50 – ₹100", Q(price__gte=50, price__lte=100)),
    "o100": (gettext_lazy("Above ₹100"), Q(price__gt=100)),
}


CREDITS_FILE = Path(__file__).resolve().parent / "sample_images" / "credits.json"
LICENSE_NAMES = {"cc0": gettext_lazy("CC0 (public domain)"), "pdm": gettext_lazy("Public domain"), "by": "CC BY", "by-sa": "CC BY-SA"}

# (icon, title, text) shown under the home banner
PERKS = [
    ("truck", gettext_lazy("Free delivery"), gettext_lazy("above ₹300")),
    ("store", gettext_lazy("Store pickup"), gettext_lazy("at your time")),
    ("clock", gettext_lazy("Pick exact time"), gettext_lazy("hour & minute")),
    ("shield", gettext_lazy("Pay on delivery"), gettext_lazy("cash or UPI")),
]
RAIL_SIZE = 12
HOME_RAILS = 8  # category rows on the home page; the rest are under Shop by category
HIGHLIGHTS = [
    ("truck", gettext_lazy("Free delivery"), gettext_lazy("On orders above ₹300")),
    ("check-circle", gettext_lazy("Quality checked"), gettext_lazy("Picked and packed with care")),
    ("shield", gettext_lazy("Pay on delivery"), gettext_lazy("Cash or UPI when your order arrives")),
]


@lru_cache(maxsize=1)
def _hero_image():
    return static("img/hero.jpg") if finders.find("img/hero.jpg") else ""


def _promos(categories):
    """Banner slides for the home page (built from the shop's own photos)."""
    by_slug = {c.slug: c for c in categories}

    def img(slug):
        c = by_slug.get(slug)
        return c.image.url if c and c.image else _hero_image()

    first = next(iter(by_slug.values()), None)
    rice = by_slug.get("rice") or first
    return [
        {"eyebrow": _("5, 10 and 26 kg bags"), "title": _("Your favourite rice brands"),
         "text": _("Nei kitchadi, jeera, idly and basmati rice"),
         "cta": _("Shop rice"), "href": rice.get_absolute_url() if rice else "/products/",
         "image": img("rice"), "bg": "from-brand-800 to-brand-600", "chip": "bg-white/15 text-white"},
        {"eyebrow": _("Save on every order"), "title": _("Free delivery above ₹300"), "text": _("₹30 below that · within 5 km"),
         "cta": _("Start shopping"), "href": "/products/", "image": img("dhal-pulses"),
         "bg": "from-accent-800 to-accent-600", "chip": "bg-white/15 text-white"},
        {"eyebrow": _("Skip the queue"), "title": _("Pick up at your time"), "text": _("Choose the exact hour and minute"),
         "cta": _("Browse categories"), "href": "/categories/", "image": img("masala"),
         "bg": "from-[#1e3a8a] to-[#2563eb]", "chip": "bg-white/15 text-white"},
    ]


def _order_again(user, limit=RAIL_SIZE):
    """Products this customer bought before (most recent first)."""
    if not user.is_authenticated:
        return []
    from orders.models import OrderItem
    ids = []
    for pid in (OrderItem.objects.filter(order__user=user, product__isnull=False)
                .order_by("-order__created_at").values_list("product_id", flat=True)[:60]):
        if pid not in ids:
            ids.append(pid)
    found = {p.pk: p for p in Product.objects.visible().filter(pk__in=ids[:limit])}
    seen, again = set(), []
    for p in (found[i] for i in ids if i in found):
        if p.item_id not in seen:  # one card per item, showing the size bought last
            seen.add(p.item_id)
            again.append(p)
    return again


def _products_in_order():
    return one_per_item(Product.objects.visible()).order_by("category__display_order", "-is_featured", "name")


def _popular(products):
    """The popular ones, taking one from each category in turn. Without any: the first products."""
    turn, ranked = {}, []
    for p in (x for x in products if x.is_featured):
        turn[p.category_id] = turn.get(p.category_id, 0) + 1
        ranked.append((turn[p.category_id], len(ranked), p))
    return [p for _turn, _n, p in sorted(ranked, key=lambda x: x[:2])][:RAIL_SIZE] or products[:RAIL_SIZE]


def suggestions(user):
    """For the empty cart: what this customer bought before, else popular products."""
    again = _order_again(user)
    return {"order_again": bool(again), "suggested": with_packs(again or _popular(list(_products_in_order())))}


def home(request):
    products = list(_products_in_order())
    categories = list(Category.objects.filter(is_active=True))

    featured = _popular(products)
    deals = sorted((p for p in products if p.discount_percent), key=lambda p: -p.discount_percent)[:RAIL_SIZE]

    by_category = {}
    for p in products:
        by_category.setdefault(p.category_id, []).append(p)
    rails = [(c, by_category[c.pk][:RAIL_SIZE], len(by_category[c.pk])) for c in categories if c.pk in by_category][:HOME_RAILS]
    best_saving = max((p.discount_percent for p in deals), default=0)

    again = _order_again(request.user)
    with_packs([*again, *featured, *deals, *(p for rail in rails for p in rail[1])])

    return render(request, "catalog/home.html", {
        "featured": featured, "deals": deals, "rails": rails, "categories": categories,
        "perks": PERKS, "hero_image": _hero_image(), "promos": _promos(categories),
        "order_again": again, "best_saving": best_saving,
    })


def categories(request):
    cats = (Category.objects.filter(is_active=True)
            .annotate(n=item_count()).order_by("display_order", "name"))
    return render(request, "catalog/categories.html", {"categories": cats})


def _product_listing(request, queryset, extra):
    q = request.GET.get("q", "").strip()
    if q:
        for word in q.split()[:5]:
            queryset = queryset.filter(Q(name__icontains=word) | Q(name_ta__icontains=word) | Q(brand__icontains=word)
                                       | Q(category__name__icontains=word) | Q(category__name_ta__icontains=word)
                                       | Q(description__icontains=word))
    in_stock_only = request.GET.get("in_stock") == "1"
    offer_only = request.GET.get("offer") == "1"
    price_key = request.GET.get("price", "")
    if in_stock_only:
        queryset = queryset.filter(is_available=True, stock__gt=0)
    if offer_only:
        queryset = queryset.filter(mrp__gt=F("price"))
    if price_key in PRICE_BUCKETS:
        queryset = queryset.filter(PRICE_BUCKETS[price_key][1])
    else:
        price_key = ""
    sort = request.GET.get("sort", "name")
    if sort not in SORTS:
        sort = "name"
    queryset = one_per_item(queryset).order_by(*SORTS[sort][1])
    page = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get("page"))
    page.object_list = with_packs(page.object_list)
    all_categories = (Category.objects.filter(is_active=True)
                      .annotate(n=item_count()).order_by("display_order", "name"))
    context = {
        "page": page, "q": q, "sort": sort, "sort_label": SORTS[sort][0],
        "sorts": [(k, v[0]) for k, v in SORTS.items()], "all_categories": all_categories,
        "in_stock_only": in_stock_only, "offer_only": offer_only, "price_key": price_key,
        "price_buckets": [(k, v[0]) for k, v in PRICE_BUCKETS.items()],
        "filter_count": sum([in_stock_only, offer_only, bool(price_key)]),
    }
    context.update(extra)
    return render(request, "catalog/product_list.html", context)


def product_list(request):
    products = Product.objects.visible().select_related("category")
    q = request.GET.get("q", "").strip()
    title = _('Results for "%(q)s"') % {"q": q} if q else _("All products")
    return _product_listing(request, products, {"title": title})


def category_detail(request, slug):
    category = get_object_or_404(Category, slug=slug, is_active=True)
    products = Product.objects.visible().filter(category=category).select_related("category")
    return _product_listing(request, products, {"title": category.local_name, "category": category})


def product_detail(request, slug):
    product = get_object_or_404(Product.objects.visible().select_related("category"), slug=slug)
    with_packs([product])
    related = with_packs(one_per_item(Product.objects.visible().filter(category=product.category)
                                      .exclude(Q(pk=product.item_id) | Q(pack_of=product.item_id)))[:RAIL_SIZE])
    return render(request, "catalog/product_detail.html",
                  {"product": product, "related": related, "highlights": HIGHLIGHTS})


def policy(request, slug):
    """Privacy, terms, refunds and delivery pages. The words are in policies.py."""
    from orders.models import StoreSettings
    if slug not in POLICIES:
        raise Http404
    store = StoreSettings.get()
    values = {"charge": rupees(store.delivery_charge), "free": rupees(store.free_delivery_above),
              "minimum": rupees(store.min_order_value), "opens": date_format(store.opening_time, "g:i A"),
              "closes": date_format(store.closing_time, "g:i A")}
    icon, title, summary, sections = POLICIES[slug]
    shown = []
    for heading, lines in sections:
        lines = [str(line) % values if "%(" in str(line) else str(line) for line in lines]
        shown.append((heading, [(line.startswith("- "), line.removeprefix("- ")) for line in lines]))
    return render(request, "catalog/policy.html", {
        "slug": slug, "title": title, "summary": summary, "sections": shown, "updated": UPDATED,
        "policies": [(s, p[0], p[1]) for s, p in POLICIES.items()]})


def credits(request):
    """Photo credits for the sample images (required for CC BY / CC BY-SA photos)."""
    items = []
    if CREDITS_FILE.exists():
        for key, c in json.loads(CREDITS_FILE.read_text(encoding="utf-8")).items():
            name = _("Home page banner") if key == "hero" else key.removeprefix("cat-").replace("-", " ").title()
            if key.startswith("cat-"):
                name = _("%(name)s (category)") % {"name": name}
            items.append({**c, "name": name, "license_name": LICENSE_NAMES.get(c.get("license"), c.get("license"))})
    return render(request, "catalog/credits.html", {"items": items})


def set_language(request, code):
    """EN | தமிழ் switch: remember the choice for a year and go back to the same page."""
    code = code if code in dict(settings.LANGUAGES) else settings.LANGUAGE_CODE
    back = request.GET.get("next") or request.META.get("HTTP_REFERER") or "/"
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = "/"
    response = redirect(back)
    response.set_cookie(settings.LANGUAGE_COOKIE_NAME, code, max_age=365 * 24 * 3600, samesite="Lax")
    return response


def suggest(request):
    """Live search suggestions for the search box (JSON)."""
    q = request.GET.get("q", "").strip()[:60]
    if len(q) < 1:
        popular = one_per_item(Product.objects.visible().filter(is_featured=True)).order_by("name")[:6]
        return JsonResponse({"q": "", "popular": [p.local_name for p in popular], "products": [], "categories": []})
    words = q.split()[:5]
    qs = Product.objects.visible()
    for w in words:
        qs = qs.filter(Q(name__icontains=w) | Q(name_ta__icontains=w) | Q(brand__icontains=w)
                       | Q(category__name__icontains=w) | Q(category__name_ta__icontains=w))
    # names that start with the query first, then the rest
    starts = lambda p: p.name.lower().startswith(q.lower()) or p.name_ta.startswith(q)  # noqa: E731
    items = sorted(one_per_item(qs)[:60], key=lambda p: (not starts(p), not p.in_stock, p.local_name))[:6]
    cats = Category.objects.filter(Q(name__icontains=q) | Q(name_ta__icontains=q), is_active=True)[:3]
    return JsonResponse({
        "q": q,
        "products": [{
            "name": p.local_name, "unit": p.unit_label, "price": rupees(p.price),
            "mrp": rupees(p.mrp) if p.discount_percent else "", "url": p.get_absolute_url(),
            "image": p.image.url if p.image else "", "in_stock": p.in_stock,
        } for p in items],
        "categories": [{"name": c.local_name, "url": c.get_absolute_url(), "image": c.image.url if c.image else ""} for c in cats],
    })
