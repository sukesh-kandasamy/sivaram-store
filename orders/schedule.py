"""Admin page: orders laid out by their delivery / pickup time, one day at a time."""
import datetime as dt

from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from catalog.templatetags.shop import rupees

from .dashboard import OPEN_STATUSES, STATUS_STYLE
from .models import Order, OrderItem, StoreSettings
from .roles import can_see_sales
from .steps import order_card

PARTS = [("Morning", "wb_twilight", 0, 12), ("Afternoon", "light_mode", 12, 17), ("Evening", "dark_mode", 17, 24)]
DONE = {Order.Status.DELIVERED, Order.Status.COLLECTED}


def _parse_day(value, fallback):
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        return fallback


def schedule_view(model_admin, request):
    if not model_admin.has_view_permission(request):
        raise PermissionDenied
    today = timezone.localdate()
    now = timezone.localtime()
    store = StoreSettings.get()
    day = _parse_day(request.GET.get("day"), today)
    kind = request.GET.get("type", "")
    if kind not in ("", "delivery", "pickup"):
        kind = ""
    show_cancelled = request.GET.get("cancelled") == "1"

    tz = timezone.get_current_timezone()
    start = dt.datetime.combine(day, dt.time.min, tzinfo=tz)
    qs = (Order.objects.filter(scheduled_for__gte=start, scheduled_for__lt=start + dt.timedelta(days=1))
          .select_related("bill").prefetch_related(Prefetch("items", queryset=OrderItem.objects.order_by("pk")))
          .order_by("scheduled_for", "pk"))
    every = list(qs)  # whole day, for the summary numbers
    orders = [o for o in every
              if (show_cancelled or o.status != Order.Status.CANCELLED) and (not kind or o.fulfilment == kind)]

    # ---- rows grouped Morning / Afternoon / Evening ----
    gap = dt.timedelta(minutes=store.delivery_gap_minutes)
    parts = []
    for name, icon, h1, h2 in PARTS:
        rows = []
        for o in orders:
            at = timezone.localtime(o.scheduled_for)
            if not (h1 <= at.hour < h2):
                continue
            tone, status_icon = STATUS_STYLE.get(o.status, ("grey", "circle"))
            items = list(o.items.all())
            open_ = o.status in OPEN_STATUSES
            rows.append({
                "o": o, "c": order_card(o), "time": at.strftime("%I:%M").lstrip("0"), "ampm": at.strftime("%p"),
                "until": (at + gap).strftime("%I:%M %p").lstrip("0") if o.fulfilment == "delivery" and gap else "",
                "tone": tone, "icon": status_icon,
                "late": open_ and at < now, "soon": open_ and now <= at <= now + dt.timedelta(hours=1),
                "items": items, "n_items": len(items),
                "url": reverse("admin:orders_order_change", args=[o.pk]),
            })
        if rows:
            parts.append({"name": name, "icon": icon, "rows": rows})

    # ---- day tabs: yesterday … last bookable day, with order counts ----
    first, last = today - dt.timedelta(days=1), today + dt.timedelta(days=store.max_days_ahead)
    counts = {}
    span = (Order.objects.exclude(status=Order.Status.CANCELLED)
            .filter(scheduled_for__gte=dt.datetime.combine(min(first, day), dt.time.min, tzinfo=tz),
                    scheduled_for__lt=dt.datetime.combine(max(last, day) + dt.timedelta(days=1), dt.time.min, tzinfo=tz))
            .values_list("scheduled_for", flat=True))
    for t in span:
        d = timezone.localtime(t).date()
        counts[d] = counts.get(d, 0) + 1
    days, d = [], min(first, day)
    while d <= max(last, day):
        label = "Today" if d == today else "Tomorrow" if d == today + dt.timedelta(days=1) else \
            "Yesterday" if d == today - dt.timedelta(days=1) else d.strftime("%a")
        days.append({"date": d, "iso": d.isoformat(), "label": label, "count": counts.get(d, 0), "on": d == day})
        d += dt.timedelta(days=1)

    live = [o for o in every if o.status != Order.Status.CANCELLED]
    summary = [
        {"label": "Orders", "value": len(live), "icon": "receipt_long", "tone": "blue"},
        {"label": "Home deliveries", "value": sum(o.fulfilment == "delivery" for o in live), "icon": "local_shipping", "tone": "violet"},
        {"label": "Store pickups", "value": sum(o.fulfilment == "pickup" for o in live), "icon": "storefront", "tone": "amber"},
        {"label": "Still to do", "value": sum(o.status in OPEN_STATUSES for o in live), "icon": "pending_actions", "tone": "red"},
        {"label": "Order value", "value": rupees(sum((o.total for o in live), 0)), "icon": "payments", "tone": "green"},
    ]

    if not can_see_sales(request):
        summary.pop()  # the day's value is for the owner

    def link(**changes):
        params = {"day": day.isoformat(), "type": kind, "cancelled": "1" if show_cancelled else ""}
        params.update(changes)
        return "?" + "&".join(f"{k}={v}" for k, v in params.items() if v)

    context = {
        **model_admin.admin_site.each_context(request),
        "title": "Delivery schedule",
        "day": day, "today": today, "days": [dict(x, href=link(day=x["iso"])) for x in days],
        "prev_href": link(day=(day - dt.timedelta(days=1)).isoformat()),
        "next_href": link(day=(day + dt.timedelta(days=1)).isoformat()),
        "parts": parts, "summary": summary, "count": len(orders),
        "kind": kind, "show_cancelled": show_cancelled,
        "type_links": [("", "All", "list", link(type="")), ("delivery", "Delivery", "local_shipping", link(type="delivery")),
                       ("pickup", "Pickup", "storefront", link(type="pickup"))],
        "cancelled_href": link(cancelled="" if show_cancelled else "1"),
        "list_url": reverse("admin:orders_order_changelist") + f"?scheduled_for__day={day.day}&scheduled_for__month={day.month}&scheduled_for__year={day.year}",
        "gap": store.delivery_gap_minutes, "is_today": day == today,
        "can_change": model_admin.has_change_permission(request), "here": link(),
    }
    return TemplateResponse(request, "admin/orders/schedule.html", context)
