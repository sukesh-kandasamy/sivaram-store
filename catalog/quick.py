"""Two quick admin pages for daily work, linked from the menu.

  Stock           plus / minus buttons and an in-stock switch that save at once (helpers may use it)
  Today's prices  type the day's prices and save them together (owner only)
"""
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from .models import Category, Product

MAX_STOCK, MAX_PRICE = Decimal("99999"), Decimal("99999")


def can_change_stock(request):
    return request.user.has_perm("catalog.change_stock") or request.user.has_perm("catalog.change_product")


def _number(text):
    """A number from 0 up with at most 2 decimals, or None."""
    try:
        value = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or value != value.quantize(Decimal("0.01")):
        return None
    return value


def _plain(value):
    """10.00 -> 10, 2.50 -> 2.5 (for the boxes on the page)."""
    return f"{value.normalize():f}"


def _state(p):
    if not p.is_available:
        return {"label": "Switched off", "tone": "grey"}
    if p.stock <= 0:
        return {"label": "Out of stock", "tone": "red"}
    return {"label": "Low", "tone": "amber"} if p.low_stock else {"label": "In stock", "tone": "green"}


def stock_view(model_admin, request):
    if not can_change_stock(request):
        raise PermissionDenied
    q, cat, show = (request.GET.get(k, "").strip() for k in ("q", "cat", "show"))
    low = Q(stock__lte=Product.LOW_STOCK) | Q(is_available=False)
    qs = Product.objects.filter(is_active=True).select_related("category")
    n_low = qs.filter(low).count()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(name_ta__icontains=q) | Q(brand__icontains=q))
    if cat.isdigit():
        qs = qs.filter(category_id=cat)
    if show == "low":
        qs = qs.filter(low)
    base = reverse("admin:catalog_product_stock")

    def link(**params):
        return f"{base}?{urlencode(params)}" if params else base

    plain = not (q or cat or show)
    chips = [{"label": "All", "on": plain, "href": link()},
             {"label": f"Low or out ({n_low})", "on": show == "low", "href": link(show="low")}]
    chips += [{"label": c.name, "on": cat == str(c.pk), "href": link(cat=c.pk)}
              for c in Category.objects.filter(products__is_active=True).distinct()]
    return TemplateResponse(request, "admin/catalog/stock.html", {
        **model_admin.admin_site.each_context(request), "title": "Stock",
        "rows": [{"p": p, "stock": _plain(p.stock), **_state(p)} for p in qs.order_by("category__display_order", "name", "price")],
        "q": q, "chips": chips, "base": base,
    })


def stock_save_view(model_admin, request):
    """POST product=<id> with one of: add=<+1/-1>, stock=<number>, available=<1/0>. Answers with the new state."""
    if not can_change_stock(request):
        return JsonResponse({"ok": False, "message": "You don't have permission to change stock."}, status=403)
    pk = request.POST.get("product", "")
    with transaction.atomic():
        p = Product.objects.select_for_update().filter(pk=pk if pk.isdigit() else 0).first()
        if not p:
            return JsonResponse({"ok": False, "message": "That product was not found. Please refresh the page."}, status=404)
        error, changes = "", {}
        if "available" in request.POST:
            changes["is_available"] = request.POST["available"] == "1"
        elif "add" in request.POST:
            try:
                changes["stock"] = min(MAX_STOCK, max(Decimal("0"), p.stock + int(request.POST["add"])))
            except ValueError:
                error = "Something went wrong. Please refresh the page."
        else:
            value = _number(request.POST.get("stock"))
            if value is None or value > MAX_STOCK:
                error = "Type a number like 12 or 2.5."
            else:
                changes["stock"] = value
        if changes:
            Product.objects.filter(pk=p.pk).update(**changes, updated_at=timezone.now())
            p.refresh_from_db()
    state = _state(p)
    message = error or f"{p.name}: {_plain(p.stock)} left" + (", switched off" if not p.is_available else "")
    if not error and changes.get("is_available") and p.stock <= 0:
        message = f"{p.name} is on, but shows as out of stock until you add a number."
    return JsonResponse({"ok": not error, "message": message, "stock": _plain(p.stock), "available": p.is_available, **state})


def prices_view(model_admin, request):
    """Only prices typed over on this page are saved, so a price changed elsewhere meanwhile isn't put back."""
    if not model_admin.has_change_permission(request):
        raise PermissionDenied
    cat = request.GET.get("cat", "")
    qs = Product.objects.filter(is_active=True).select_related("category").order_by("category__display_order", "name", "price")
    if cat.isdigit():
        qs = qs.filter(category_id=cat)
    elif cat != "all":
        cat, qs = "", qs.filter(category__slug__in=Product.FRESH_CATEGORIES)
    products, typed, errors, changed = list(qs), {}, {}, []
    base = reverse("admin:catalog_product_prices")
    here = f"{base}?cat={cat}" if cat else base

    if request.method == "POST":
        for p in products:
            text, old = request.POST.get(f"price_{p.pk}"), _number(request.POST.get(f"old_{p.pk}"))
            if text is None:
                continue
            typed[p.pk], value = text, _number(text)
            if value is None or value > MAX_PRICE:
                errors[p.pk] = "Type a price like 40 or 42.50."
            elif value == 0:
                errors[p.pk] = "The price can't be 0. To stop selling it, switch it off on the Stock page."
            elif value != old and value != p.price:
                changed.append((p, value))
        if not errors:
            now = timezone.now()
            with transaction.atomic():
                for p, value in changed:
                    Product.objects.filter(pk=p.pk).update(price=value, updated_at=now)
            if changed:
                n = len(changed)
                messages.success(request, f"{n} price{'' if n == 1 else 's'} saved. Customers see {'it' if n == 1 else 'them'} now.")
            else:
                messages.info(request, "No prices were changed.")
            return redirect(here)
        messages.error(request, "Nothing is saved yet. Please correct the prices marked in red.")

    chips = [{"label": "Vegetables & fruits", "on": not cat, "href": base}]
    chips += [{"label": c.name, "on": cat == str(c.pk), "href": f"{base}?cat={c.pk}"}
              for c in Category.objects.filter(products__is_active=True).exclude(slug__in=Product.FRESH_CATEGORIES).distinct()]
    chips.append({"label": "All", "on": cat == "all", "href": f"{base}?cat=all"})
    return TemplateResponse(request, "admin/catalog/prices.html", {
        **model_admin.admin_site.each_context(request), "title": "Today's prices",
        "rows": [{"p": p, "old": _plain(p.price), "value": typed.get(p.pk, _plain(p.price)), "error": errors.get(p.pk)}
                 for p in products],
        "chips": chips, "here": here,
    })
