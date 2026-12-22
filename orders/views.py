import json
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import dateformat, timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import get_language, gettext as _
from django.views.decorators.http import require_POST

from catalog.models import Product
from catalog.templatetags.shop import rupees
from catalog.views import suggestions

from .bills import bill_pdf, pdf_response
from .cart import Cart, make_bill
from .forms import CheckoutForm
from .models import SLOT_BUSY, Order, OrderEvent, OrderItem, PushSubscription, StoreSettings
from .push import event_title


def _is_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


# ---------------- Cart ----------------
def _cart_context(request, cart=None):
    cart = cart or Cart(request)
    store = StoreSettings.get()
    lines = cart.lines()
    savings = sum(((l.product.mrp - l.product.price) * l.quantity for l in lines
                   if l.product.mrp and l.product.mrp > l.product.price), 0)
    return {"lines": lines, "bill": make_bill(cart.subtotal, store), "store_settings": store, "savings": savings,
            **({} if lines else suggestions(request.user))}


def cart_detail(request):
    return render(request, "orders/cart.html", _cart_context(request))


@require_POST
def cart_update(request):
    """Add / increase / decrease / remove / set a product. Works with or without JavaScript."""
    cart = Cart(request)
    product = get_object_or_404(Product.objects.visible(), pk=request.POST.get("product"))
    action = request.POST.get("action", "add")
    before = cart.quantity(product.pk)
    undo = None
    if action in ("add", "inc"):
        qty = cart.add(product, 1)
        if qty == before:
            msg = _("Out of stock") if qty == 0 else _("Only %(count)s available") % {"count": qty}
        else:
            msg = ""
    elif action == "dec":
        qty, msg = cart.add(product, -1), ""
    elif action == "remove":
        qty, msg = cart.set(product, 0), ""
        if before:  # the toast offers Undo, which puts the same quantity back
            undo = {"product": product.pk, "quantity": before, "label": _("Undo"),
                    "text": _("Removed %(product)s") % {"product": product.local_name}}
    elif action == "set":  # Undo after removing
        try:
            qty, msg = cart.set(product, int(request.POST.get("quantity", 0))), ""
        except ValueError:
            qty, msg = before, ""
    else:
        qty, msg = before, ""

    if _is_ajax(request):
        control = render_to_string("orders/_cart_control.html",
                                   {"p": product, "qty": qty, "size": request.POST.get("size", "")}, request=request)
        data = {"qty": qty, "count": cart.count, "subtotal": rupees(cart.subtotal), "control": control, "message": msg,
                "undo": undo}
        if request.POST.get("page") == "cart":  # cart page: send back the list, bill and checkout bar
            ctx = _cart_context(request, cart)
            data["page_html"] = render_to_string("orders/_cart_body.html", ctx, request=request)
            data["bar_html"] = render_to_string("orders/_cart_checkout_bar.html", ctx, request=request)
        return JsonResponse(data)
    if msg:
        messages.info(request, _("%(product)s: %(message)s.") % {"product": product.local_name, "message": msg.lower()})
    elif undo:
        messages.info(request, undo["text"])
    nxt = request.POST.get("next")
    if not (nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()})):
        nxt = reverse("orders:cart")
    return redirect(nxt)


@require_POST
def cart_clear(request):
    """Empty the whole cart (the page asks "Clear your cart?" first)."""
    Cart(request).clear()
    messages.info(request, _("Your cart is cleared."))
    return redirect("orders:cart")


# ---------------- Checkout ----------------
@login_required
def checkout(request):
    cart = Cart(request)
    store = StoreSettings.get()
    lines = cart.lines()
    if not lines:
        messages.info(request, _("Your cart is empty."))
        return redirect("orders:cart")
    if not store.accepting_orders:
        messages.warning(request, store.closed_message or _("Online orders are paused right now."))
        return redirect("orders:cart")

    addresses = list(request.user.addresses.all())
    default_fulfilment = Order.Fulfilment.DELIVERY if store.delivery_enabled else Order.Fulfilment.PICKUP
    earliest = store.earliest_slot()
    form = CheckoutForm(request.POST or None, user=request.user, store=store, initial={
        "fulfilment": default_fulfilment,
        "address": next((a.pk for a in addresses if a.is_default), None),
        "date": earliest.date(), "time": earliest.strftime("%H:%M"),
    })

    fulfilment = request.POST.get("fulfilment") or default_fulfilment
    if fulfilment not in Order.Fulfilment.values:
        fulfilment = default_fulfilment
    bill = make_bill(cart.subtotal, store, fulfilment)

    if request.method == "POST" and form.is_valid():
        if bill.below_minimum:
            messages.error(request, _("Minimum order is %(amount)s. Please add a few more items.")
                           % {"amount": rupees(bill.min_order)})
        else:
            order, problems = _place_order(request, cart, form.cleaned_data, store)
            if order:
                cart.clear()
                return redirect(reverse("orders:detail", args=[order.number]) + "?placed=1")
            for p in problems:
                messages.error(request, p)
            if any(p.startswith(str(SLOT_BUSY)) for p in problems):  # same language on both sides
                return redirect("orders:checkout")  # just pick another time
            return redirect("orders:cart")

    profile = getattr(request.user, "profile", None)
    today = timezone.localdate()
    boards = _slot_boards(store, form, fulfilment)
    return render(request, "orders/checkout.html", {
        "form": form, "lines": lines, "bill": bill, "store_settings": store, "addresses": addresses,
        "bill_delivery": make_bill(cart.subtotal, store, "delivery"), "bill_pickup": make_bill(cart.subtotal, store, "pickup"),
        "now_ymd": today.strftime("%Y%m%d"), "tomorrow_ymd": (today + timedelta(days=1)).strftime("%Y%m%d"),
        "dates": store.available_dates(), "earliest": earliest, "fulfilment": fulfilment,
        "boards": boards, "date_cards": _date_cards(store, boards),
        "selected_date": form["date"].value(), "selected_address": str(form["address"].value() or ""),
        "has_phone": bool(profile),
    })


def _slot_boards(store, form, fulfilment):
    """Time chips for every date, for delivery and pickup (the page shows the matching one)."""
    chosen = str(form["time"].value() or "")[:5]
    chosen_date = str(form["date"].value() or "")
    boards = []
    for mode in [m for m, on in ((Order.Fulfilment.DELIVERY, store.delivery_enabled),
                                 (Order.Fulfilment.PICKUP, store.pickup_enabled)) if on]:
        for d in store.available_dates():
            board = store.slot_board(d, mode)
            ymd = d.strftime("%Y-%m-%d")
            boards.append({"mode": mode, "date": ymd, "free": board["free"], "parts": board["parts"],
                           "chosen": chosen, "current": mode == fulfilment and ymd == chosen_date})
    if boards and not any(b["current"] for b in boards):  # chosen date no longer offered
        mine = [b for b in boards if b["mode"] == fulfilment] or boards
        mine[0]["current"] = True
    return boards


def _date_cards(store, boards):
    """One card per date: label (Today / Tomorrow / Thu), day, month and free-slot counts."""
    today = timezone.localdate()
    free = {(b["mode"], b["date"]): b["free"] for b in boards}
    current = next((b["date"] for b in boards if b["current"]), "")
    cards = []
    for d in store.available_dates():
        ymd = d.strftime("%Y-%m-%d")
        cards.append({
            "value": ymd, "day": d.day, "month": dateformat.format(d, "M"), "checked": ymd == current,
            "label": _("Today") if d == today else _("Tomorrow") if d == today + timedelta(days=1) else dateformat.format(d, "D"),
            "long": dateformat.format(d, "D j M"),
            "free_delivery": free.get((Order.Fulfilment.DELIVERY, ymd)),
            "free_pickup": free.get((Order.Fulfilment.PICKUP, ymd)),
        })
    return cards


@transaction.atomic
def _place_order(request, cart, data, store):
    """Create the order and reduce stock. Returns (order, []) or (None, [problems])."""
    lines = cart.lines()
    ids = [l.product.pk for l in lines]
    products = Product.objects.select_for_update().in_bulk(ids)
    problems = []
    for l in lines:
        p = products.get(l.product.pk)
        if not p or not p.is_active or not p.in_stock:
            problems.append(_("%(product)s is now out of stock. Please remove it from your cart.")
                            % {"product": l.product.local_name})
        elif p.stock < l.quantity:
            problems.append(_("Only %(count)s of %(product)s left. Please update your cart.")
                            % {"count": int(p.stock), "product": p.local_name})
    if problems:
        return None, problems

    subtotal = sum((products[l.product.pk].price * l.quantity for l in lines), Decimal("0"))
    fulfilment = data["fulfilment"]
    # someone may have booked the same delivery time a moment ago
    clash = store.validate_slot(data["scheduled_for"], fulfilment=fulfilment)
    if clash:
        return None, [clash]
    fee = store.delivery_fee(subtotal) if fulfilment == Order.Fulfilment.DELIVERY else Decimal("0")
    user = request.user
    profile = getattr(user, "profile", None)
    address = data.get("address_obj")
    order = Order.objects.create(
        user=user, fulfilment=fulfilment, scheduled_for=data["scheduled_for"],
        customer_name=(address.full_name if address else user.get_full_name()) or user.username,
        customer_phone=(address.phone if address else (profile.phone if profile else "")),
        address=address.one_line if address else "", pincode=address.pincode if address else "",
        notes=data.get("notes", ""), payment_method=data["payment"],
        subtotal=subtotal, delivery_fee=fee, total=subtotal + fee,
    )
    OrderItem.objects.bulk_create([
        OrderItem(order=order, product=products[l.product.pk], name=products[l.product.pk].name,
                  unit_label=products[l.product.pk].unit_label, price=products[l.product.pk].price, quantity=l.quantity,
                  gst_rate=products[l.product.pk].gst_rate, hsn_code=products[l.product.pk].hsn_code)
        for l in lines
    ])
    for l in lines:
        Product.objects.filter(pk=l.product.pk).update(stock=F("stock") - l.quantity)
    return order, []


# ---------------- Orders ----------------
@login_required
def order_list(request):
    orders = request.user.orders.prefetch_related("items")
    return render(request, "orders/order_list.html", {"orders": orders})


@login_required
def order_detail(request, number):
    order = get_object_or_404(Order.objects.prefetch_related("items"), number=number, user=request.user)
    return render(request, "orders/order_detail.html", {
        "order": order, "just_placed": request.GET.get("placed") == "1"})


@login_required
def order_bill(request, number):
    """Download the bill PDF, in the language the customer is using."""
    order = get_object_or_404(Order, number=number, user=request.user)
    if not order.bill_ready:
        messages.info(request, _("The bill is ready to download once the shop confirms your order."))
        return redirect(order.get_absolute_url())
    return pdf_response(bill_pdf([order]), f"bill-{order.number}.pdf")


@login_required
@require_POST
def order_cancel(request, number):
    order = get_object_or_404(Order, number=number, user=request.user)
    if order.can_cancel:
        order.cancel(by_customer=True)
        messages.success(request, _("Order %(number)s has been cancelled.") % {"number": order.number})
    else:
        messages.error(request, _("This order is already being prepared and can't be cancelled online. "
                                   "Please call the shop."))
    return redirect(order.get_absolute_url())


@login_required
@require_POST
def order_reorder(request, number):
    order = get_object_or_404(Order.objects.prefetch_related("items"), number=number, user=request.user)
    cart = Cart(request)
    skipped = []
    for item in order.items.all():
        product = Product.objects.visible().filter(pk=item.product_id).first() if item.product_id else None
        if not product or cart.add(product, item.quantity) == 0:
            skipped.append(item.local_name)
    if skipped:
        messages.info(request, _("Not available right now: %(items)s") % {"items": ", ".join(skipped)})
    else:
        messages.success(request, _("Items added to your cart."))
    return redirect("orders:cart")


@login_required
def notifications(request):
    """The customer's bell: the latest steps the shop made on their orders (static/js/store.js asks now and then)."""
    events = (OrderEvent.objects.filter(order__user=request.user, by_customer=False)
              .select_related("order").order_by("-pk")[:20])
    return JsonResponse({"items": [{
        "id": e.pk,
        "title": event_title(e),
        "text": str(e.notice),
        "icon": Order.STEP_ICONS.get(e.status, "receipt"),
        "cancelled": e.status == Order.Status.CANCELLED,
        "url": e.order.get_absolute_url(),
        "at": e.created_at.isoformat(),
    } for e in events]}, headers={"Cache-Control": "no-store"})


# ---------------- Phone/desktop alerts (Web Push, see orders/push.py) ----------------
PUSH_SESSION_KEY = "push_endpoint"


def _push_body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


@login_required
@require_POST
def push_subscribe(request):
    """Remember this device's push address so order updates reach it with the store closed."""
    data = _push_body(request)
    keys = (data or {}).get("keys") or {}
    endpoint, p256dh, auth = (data or {}).get("endpoint"), keys.get("p256dh"), keys.get("auth")
    if not (isinstance(endpoint, str) and endpoint.startswith("https://") and len(endpoint) <= 1000
            and isinstance(p256dh, str) and 0 < len(p256dh) <= 200 and isinstance(auth, str) and 0 < len(auth) <= 100):
        return JsonResponse({"ok": False}, status=400)
    # One device, one customer: whoever signed in on it last gets its alerts
    PushSubscription.objects.update_or_create(endpoint=endpoint, defaults={
        "user": request.user, "p256dh": p256dh, "auth": auth, "language": get_language() or "en"})
    request.session[PUSH_SESSION_KEY] = endpoint
    return JsonResponse({"ok": True})


@login_required
@require_POST
def push_unsubscribe(request):
    endpoint = (_push_body(request) or {}).get("endpoint")
    if isinstance(endpoint, str):
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    request.session.pop(PUSH_SESSION_KEY, None)
    return JsonResponse({"ok": True})


def service_worker(request):
    """The browser's background script. Served from the site root so it can look after every page."""
    response = render(request, "sw.js", content_type="application/javascript")
    response["Cache-Control"] = "no-cache"
    return response


def web_manifest(request):
    """Lets customers add the store to their home screen (iPhones need this for alerts)."""
    return JsonResponse({
        "name": settings.STORE_NAME, "short_name": settings.STORE_NAME, "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#fff6ec", "theme_color": "#ffffff",
        "icons": [
            {"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("img/icon-512-maskable.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, content_type="application/manifest+json")
