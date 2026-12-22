"""One-tap order steps in the admin: Confirm -> Packed -> Out for delivery / Ready -> Delivered / Collected.

  next_step(order)  the one button an order shows now
  apply_step(...)   does it, and returns what Undo needs
  order_card(order) everything the order row / order page buttons print (templates/admin/orders/_*.html)
  step_view, undo_view   the JSON addresses static/js/admin-tools.js posts to
"""
from urllib.parse import urlencode

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from catalog.admin_ui import when
from catalog.templatetags.shop import rupees

from .bills import street
from .models import Order

S, P = Order.Status, Order.PaymentStatus
STATUS_STYLE = {  # (css tone, Material icon)
    "placed": ("amber", "fiber_new"), "confirmed": ("blue", "thumb_up"), "packed": ("blue", "inventory_2"),
    "out_for_delivery": ("violet", "local_shipping"), "ready_for_pickup": ("violet", "storefront"),
    "delivered": ("green", "task_alt"), "collected": ("green", "task_alt"), "cancelled": ("red", "cancel"),
}
UNDO_SECONDS = 120  # the button shows for a few seconds; this is the longest the server accepts it
UNDO_SALT = "order-step-undo"


def next_step(order):
    """(button label, icon, new status) or None when the order is finished."""
    pickup = order.fulfilment == Order.Fulfilment.PICKUP
    return {
        S.PLACED: ("Confirm", "thumb_up", S.CONFIRMED),
        S.CONFIRMED: ("Mark packed", "inventory_2", S.PACKED),
        S.PACKED: (("Ready for pickup", "storefront", S.READY_FOR_PICKUP) if pickup
                   else ("Out for delivery", "local_shipping", S.OUT_FOR_DELIVERY)),
        S.OUT_FOR_DELIVERY: ("Delivered", "task_alt", S.DELIVERED),
        S.READY_FOR_PICKUP: ("Collected", "task_alt", S.COLLECTED),
    }.get(order.status)


@transaction.atomic
def apply_step(pk, target, paid_by=""):
    """Move one order on. `target` is the new status, "paid" or "cancelled".

    Returns (order, undo data), or (order, None) if that isn't the order's next step any more
    (for example someone else has already done it). Cancelling has no undo, so it returns {}.
    """
    order = Order.objects.select_for_update().get(pk=pk)
    before = [order.status, order.payment_status, order.paid_by, order.paid_at.isoformat() if order.paid_at else ""]
    step = next_step(order)
    if target == S.CANCELLED:
        return order, ({} if order.is_active and order.cancel() else None)
    if target == "paid":
        if order.status == S.CANCELLED or order.payment_status != P.PENDING:
            return order, None
        order.payment_status, order.paid_by = P.PAID, paid_by
    elif step and target == step[2]:
        order.status = target
        if target in (S.DELIVERED, S.COLLECTED) and order.payment_status == P.PENDING:
            order.payment_status, order.paid_by = P.PAID, paid_by
    else:
        return order, None
    order.save(update_fields=["status", "payment_status", "updated_at"])
    return order, {"pk": order.pk, "before": before, "after": [order.status, order.payment_status]}


@transaction.atomic
def undo_step(data):
    """Put an order back as it was, unless it has changed again since."""
    order = Order.objects.select_for_update().get(pk=data["pk"])
    if [order.status, order.payment_status] != data["after"]:
        return False
    status, payment, paid_by, paid_at = data["before"]
    if order.status != status:
        last = order.events.filter(status=order.status).last()
        if last:
            last.delete()  # so the customer's tracking doesn't show a step that didn't happen
    # update(), not save(): going back is not a new step in the order's history
    Order.objects.filter(pk=order.pk).update(
        status=status, payment_status=payment, paid_by=paid_by,
        paid_at=parse_datetime(paid_at) if paid_at else None, updated_at=timezone.now())
    return True


# ---------------------------------------------------------------- JSON views
def _fail(message, status=400):
    return JsonResponse({"ok": False, "message": message}, status=status)


def step_view(model_admin, request):
    """POST ids=1,2 & to=<status|paid|cancelled> & paid_by=cash|upi"""
    if not model_admin.has_change_permission(request):
        return _fail("You don't have permission to change orders.", 403)
    if request.method != "POST":
        return _fail("Use the buttons on the page.", 405)
    ids = [int(x) for x in request.POST.get("ids", "").split(",") if x.strip().isdigit()][:100]
    target, paid_by = request.POST.get("to", ""), request.POST.get("paid_by", "")
    orders = {o.pk: o for o in Order.objects.filter(pk__in=ids)}
    if not orders or target not in {*S.values, "paid"}:
        return _fail("That order was not found. Please refresh the page.")
    if paid_by not in Order.PaidBy.values:
        paid_by = ""
        if target in {"paid", S.DELIVERED, S.COLLECTED} and any(o.payment_status == P.PENDING for o in orders.values()):
            return _fail("Choose how the customer paid: Cash or UPI.")
    done, undo = [], []
    for pk in orders:
        order, data = apply_step(pk, target, paid_by)
        if data is not None:
            done.append(order)
            undo += [data] if data else []
    skipped = len(orders) - len(done)
    if not done:
        return _fail("This order has already moved on. The page now shows where it is.", 409)
    what = "paid" if target == "paid" else S(target).label.lower()
    if paid_by:
        what += f", {Order.PaidBy(paid_by).label}"
    message = f"#{done[0].number}: {what}" if len(done) == 1 else f"{len(done)} orders: {what}"
    if target == S.CANCELLED:
        message += ". Items are back in stock"
    if skipped:
        message += f". {skipped} skipped, already moved on"
    return JsonResponse({"ok": True, "message": message,
                         "undo": signing.dumps(undo, salt=UNDO_SALT) if undo else ""})


def undo_view(model_admin, request):
    if not model_admin.has_change_permission(request):
        return _fail("You don't have permission to change orders.", 403)
    try:
        items = signing.loads(request.POST.get("undo", ""), salt=UNDO_SALT, max_age=UNDO_SECONDS)
    except signing.BadSignature:  # also when it is too old
        return _fail("It's too late to undo that. Open the order to change its status.")
    n = sum(undo_step(x) for x in items)
    if not n:
        return _fail("That order has changed since, so it can't be undone.", 409)
    return JsonResponse({"ok": True, "message": "Undone" if len(items) == 1 else f"Undone for {n} orders"})


# ---------------------------------------------------------------- what the templates print
def _whatsapp_text(o):
    at = when(o.scheduled_for)
    at = at[0].lower() + at[1:] if at.startswith(("Today", "Tomorrow", "Yesterday")) else at
    line = {
        S.PLACED: "We have received your order",
        S.CONFIRMED: f"Your order is confirmed for {at}",
        S.PACKED: f"Your order is packed, for {at}",
        S.OUT_FOR_DELIVERY: "Your order is on the way",
        S.READY_FOR_PICKUP: "Your order is ready to collect from the shop",
        S.DELIVERED: "Your order has been delivered. Thank you",
        S.COLLECTED: "Thank you for collecting your order",
        S.CANCELLED: "Your order has been cancelled",
    }[o.status]
    due = f" Amount to pay: {rupees(o.total)}." if o.payment_status == P.PENDING and o.is_active else ""
    return f"Hello {o.customer_name}, this is {settings.STORE_NAME}. {line}. Order #{o.number}.{due}"


def order_card(o):
    """Use with select_related("bill") and prefetch_related("items") to keep lists fast."""
    tone, icon = STATUS_STYLE.get(o.status, ("grey", "circle"))
    step = next_step(o)
    items = list(o.items.all())
    unpaid = o.payment_status == P.PENDING and o.status != S.CANCELLED
    names = ", ".join(f"{i.name} ×{i.quantity}" for i in items[:3])
    return {
        "o": o, "tone": tone, "icon": icon, "when": when(o.scheduled_for),
        "late": o.is_active and o.scheduled_for < timezone.now(),
        "items": names + (f" +{len(items) - 3} more" if len(items) > 3 else ""),
        "step": {"label": step[0], "icon": step[1], "to": step[2].value,
                 "pay": unpaid and step[2] in (S.DELIVERED, S.COLLECTED)} if step else None,
        "unpaid": unpaid, "can_cancel": o.is_active, "pickup": o.fulfilment == Order.Fulfilment.PICKUP,
        "url": reverse("admin:orders_order_change", args=[o.pk]),
        "whatsapp": f"https://wa.me/91{o.customer_phone}?" + urlencode({"text": _whatsapp_text(o)}),
        "map": "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": street(o)}) if o.address else "",
        "can_label": o.bill_ready, "can_bill": o.bill_ready or hasattr(o, "bill"),
    }
