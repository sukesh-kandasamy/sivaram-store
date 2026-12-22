"""Numbers and lists for the management panel home page (/admin/)."""
import json
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from catalog.quick import can_change_stock
from catalog.templatetags.shop import rupees

from .models import Order, StoreSettings
from .roles import can_see_sales
from .steps import STATUS_STYLE, order_card  # noqa: F401 (STATUS_STYLE is also used by schedule.py)

LOW_STOCK = 5
OPEN_STATUSES = [Order.Status.PLACED, Order.Status.CONFIRMED, Order.Status.PACKED,
                 Order.Status.OUT_FOR_DELIVERY, Order.Status.READY_FOR_PICKUP]


def _day_range(day):
    start = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
    return start, start + timedelta(days=1)


def _sales(day):
    start, end = _day_range(day)
    qs = Order.objects.filter(created_at__gte=start, created_at__lt=end).exclude(status=Order.Status.CANCELLED)
    agg = qs.aggregate(n=Count("pk"), total=Sum("total"))
    return agg["n"], agg["total"] or Decimal("0")


def _change(now, before):
    """Text like '+20% vs yesterday'."""
    if not before:
        return ("New today" if now else "No orders yet"), "flat"
    pct = round((Decimal(now) - Decimal(before)) * 100 / Decimal(before))
    return f"{'+' if pct >= 0 else ''}{pct}% vs yesterday", ("up" if pct > 0 else "down" if pct < 0 else "flat")


def dashboard_callback(request, context):
    """Helpers get the work (orders, stock); sales figures and customers are for the owner (orders/roles.py)."""
    user, today = request.user, timezone.localdate()
    sales, orders_ok = can_see_sales(request), user.has_perm("orders.view_order")
    stock_ok, products_ok = can_change_stock(request), user.has_perm("catalog.change_product")
    settings_ok = user.has_perm("orders.change_storesettings")
    orders_url = reverse("admin:orders_order_changelist")
    stock_url = reverse("admin:catalog_product_stock")
    counts = dict(Order.objects.order_by().values_list("status").annotate(n=Count("pk")))
    waiting = counts.get("placed", 0)
    packing = counts.get("confirmed", 0) + counts.get("packed", 0)
    going = counts.get("out_for_delivery", 0) + counts.get("ready_for_pickup", 0)

    kpis = []
    if orders_ok:
        kpis += [
            {"label": "New, waiting", "value": waiting, "icon": "notifications_active", "tone": "amber",
             "note": "Need confirming" if waiting else "All caught up", "trend": "alert" if waiting else "flat",
             "href": f"{orders_url}?tab=new"},
            {"label": "To pack and send", "value": packing, "icon": "inventory_2", "tone": "blue",
             "note": f"{going} on the way or ready", "trend": "flat", "href": f"{orders_url}?tab=packing"},
        ]
    if sales:
        n_today, sales_today = _sales(today)
        n_yday, sales_yday = _sales(today - timedelta(days=1))
        sales_note, sales_trend = _change(sales_today, sales_yday)
        orders_note, orders_trend = _change(n_today, n_yday)
        report = reverse("admin:orders_order_sales")
        kpis += [
            {"label": "Sales today", "value": rupees(sales_today), "icon": "payments", "tone": "green",
             "note": sales_note, "trend": sales_trend, "href": report},
            {"label": "Orders today", "value": n_today, "icon": "receipt_long", "tone": "violet",
             "note": orders_note, "trend": orders_trend, "href": report},
        ]

    open_qs = Order.objects.filter(status__in=OPEN_STATUSES)
    open_orders = []
    if orders_ok:
        open_orders = [order_card(o) for o in
                       open_qs.select_related("bill").prefetch_related("items").order_by("scheduled_for")[:8]]

    stock_qs = Product.objects.filter(is_active=True, stock__lte=LOW_STOCK).select_related("category").order_by("stock", "name")
    stock_alerts = [{"p": p, "out": p.stock <= 0} for p in stock_qs[:8]] if stock_ok else []
    context.update({
        "title": "Dashboard", "today": today, "kpis": kpis, "orders_ok": orders_ok, "stock_ok": stock_ok,
        "open_orders": open_orders, "open_count": open_qs.count(), "orders_url": orders_url,
        "can_change": user.has_perm("orders.change_order"), "settings_ok": settings_ok, "store": StoreSettings.get(),
        "stock_alerts": stock_alerts, "stock_count": stock_qs.count(), "low_stock": LOW_STOCK, "stock_url": f"{stock_url}?show=low",
        "quick_links": [link for ok, *link in [
            (orders_ok, "calendar_month", "Delivery schedule", reverse("admin:orders_order_schedule")),
            (products_ok, "sell", "Today's prices", reverse("admin:catalog_product_prices")),
            (stock_ok, "inventory", "Update stock", stock_url),
            (products_ok, "add_box", "Add product", reverse("admin:catalog_product_add")),
            (True, "storefront", "View shop", "/"),
        ] if ok],
    })
    if not sales:
        return context

    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    values = [float(_sales(d)[1]) for d in days]
    chart = {
        "labels": ["Today" if d == today else d.strftime("%a %d") for d in days],
        "datasets": [{
            "label": "Sales (₹)", "data": values,
            "backgroundColor": ["#c2532b" if d == today else "#f6c8b0" for d in days],
            "borderRadius": 6, "maxBarThickness": 42,
        }],
    }
    week_total = sum(values)

    context.update({"sales_chart": json.dumps(chart), "week_total": rupees(Decimal(str(week_total)))})
    return context
