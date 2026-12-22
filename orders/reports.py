"""Sales report for the owner: one day, week or month, on screen or as an Excel file.

Sales count orders by the day they were placed, without cancelled ones (the same as the dashboard).
Money received counts payments by the day they were marked paid, so it matches the cash box."""
import datetime as dt
import json
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.db.models import Count, DecimalField, F, Sum
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from catalog.templatetags.shop import rupees

from .models import Order, OrderItem
from .roles import can_see_sales

ZERO = Decimal("0")
PERIODS = [("day", "Day"), ("week", "Week"), ("month", "Month")]


def _span(period, day):
    """First day, day after the last, and a title."""
    if period == "day":
        return day, day + dt.timedelta(days=1), f"{day:%A}, {day.day} {day:%B %Y}"
    if period == "week":
        first = day - dt.timedelta(days=day.weekday())
        last = first + dt.timedelta(days=6)
        return first, last + dt.timedelta(days=1), f"{first.day} {first:%b} to {last.day} {last:%b %Y}"
    first = day.replace(day=1)
    return first, (first + dt.timedelta(days=32)).replace(day=1), f"{first:%B %Y}"


def sales_data(period, day):
    first, end, title = _span(period, day)
    tz = timezone.get_current_timezone()
    start_at, end_at = (dt.datetime.combine(d, dt.time.min, tzinfo=tz) for d in (first, end))
    placed = Order.objects.filter(created_at__gte=start_at, created_at__lt=end_at)
    sold = placed.exclude(status=Order.Status.CANCELLED)
    orders = list(sold.order_by("created_at"))
    total = sum((o.total for o in orders), ZERO)

    # one bar per day, or per hour when looking at a single day
    if period == "day":
        hours = [timezone.localtime(o.created_at).hour for o in orders]
        keys = list(range(min(hours + [8]), max(hours + [21]) + 1))
        labels = [dt.time(h).strftime("%I %p").lstrip("0") for h in keys]
        key_of = lambda o: timezone.localtime(o.created_at).hour  # noqa: E731
    else:
        keys = [first + dt.timedelta(days=i) for i in range((end - first).days)]
        labels = [f"{d:%a} {d.day}" if period == "week" else str(d.day) for d in keys]
        key_of = lambda o: timezone.localtime(o.created_at).date()  # noqa: E731
    bars = {k: [0, ZERO] for k in keys}
    for o in orders:
        bar = bars[key_of(o)]
        bar[0], bar[1] = bar[0] + 1, bar[1] + o.total

    paid = (Order.objects.filter(payment_status=Order.PaymentStatus.PAID, paid_at__gte=start_at, paid_at__lt=end_at)
            .exclude(status=Order.Status.CANCELLED))
    money = {"cash": [0, ZERO], "upi": [0, ZERO], "online": [0, ZERO], "": [0, ZERO]}
    for how, method, amount in paid.values_list("paid_by", "payment_method", "total"):
        row = money["online" if not how and method == Order.Payment.ONLINE else how]
        row[0], row[1] = row[0] + 1, row[1] + amount
    received = [{"label": label, "key": key, "n": money[key][0], "total": money[key][1]} for key, label in
                [("cash", "Cash"), ("upi", "UPI"), ("online", "Online"), ("", "Not recorded")]
                if key in ("cash", "upi") or money[key][0]]

    unpaid = [o.total for o in orders if o.payment_status == Order.PaymentStatus.PENDING]
    products = list(OrderItem.objects.filter(order__in=sold).values("name", "unit_label").annotate(
        qty=Sum("quantity"), n_orders=Count("order", distinct=True),
        total=Sum(F("price") * F("quantity"), output_field=DecimalField(max_digits=12, decimal_places=2)),
    ).order_by("-total", "name"))
    return {
        "period": period, "first": first, "end": end, "title": title, "orders": orders, "total": total,
        "n": len(orders), "average": (total / len(orders)).quantize(Decimal("1")) if orders else ZERO,
        "cancelled": placed.filter(status=Order.Status.CANCELLED).count(),
        "pickups": sum(o.fulfilment == Order.Fulfilment.PICKUP for o in orders),
        "bars": [(label, *bars[k]) for label, k in zip(labels, keys)],
        "received": received, "received_total": sum((r["total"] for r in received), ZERO),
        "unpaid": sum(unpaid, ZERO), "n_unpaid": len(unpaid), "products": products,
    }


def excel(d):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)

    def sheet(name, headings, rows, widths):
        ws = book.create_sheet(name)
        ws.append(headings)
        for cell in ws[1]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="15803D")
        for row in rows:
            ws.append(row)
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # a customer name like "=1+1" must stay text, never a formula
                elif isinstance(cell.value, Decimal):
                    cell.number_format = "#,##0.00"
        ws.freeze_panes = "A2"
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width

    sheet("Summary", ["Sales report", d["title"]], [
        ["Sales (₹)", d["total"]], ["Orders", d["n"]], ["Average order (₹)", d["average"]],
        ["Home deliveries", d["n"] - d["pickups"]], ["Store pickups", d["pickups"]], ["Cancelled orders", d["cancelled"]],
        *[[f"Received: {r['label']} (₹)", r["total"]] for r in d["received"]],
        ["Received in all (₹)", d["received_total"]], ["Not paid yet (₹)", d["unpaid"]]], [30, 30])
    sheet("By hour" if d["period"] == "day" else "By day", ["Hour" if d["period"] == "day" else "Day", "Orders", "Sales (₹)"],
          [list(b) for b in d["bars"]], [14, 10, 16])
    sheet("Products", ["Product", "Pack", "Sold", "Orders", "Sales (₹)"],
          [[p["name"], p["unit_label"], p["qty"], p["n_orders"], p["total"]] for p in d["products"]], [32, 14, 10, 10, 16])
    sheet("Orders", ["Order", "Placed", "Customer", "Mobile", "Type", "Status", "Payment", "Paid by", "Items (₹)", "Delivery (₹)", "Total (₹)"],
          [[o.number, timezone.localtime(o.created_at).replace(tzinfo=None), o.customer_name, o.customer_phone,
            o.get_fulfilment_display(), o.get_status_display(), o.get_payment_status_display(), o.get_paid_by_display(),
            o.subtotal, o.delivery_fee, o.total] for o in d["orders"]], [17, 18, 24, 14, 15, 17, 14, 10, 12, 13, 12])
    for cell in book["Orders"]["B"][1:]:
        cell.number_format = "dd mmm yyyy hh:mm"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def sales_view(model_admin, request):
    if not can_see_sales(request):
        raise PermissionDenied
    today = timezone.localdate()
    period = request.GET.get("period", "day")
    if period not in dict(PERIODS):
        period = "day"
    try:
        day = min(max(dt.date.fromisoformat(request.GET.get("date", "")), dt.date(2020, 1, 1)), today)
    except ValueError:
        day = today
    d = sales_data(period, day)
    if request.GET.get("download") == "excel":
        response = HttpResponse(excel(d), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="sales-{period}-{d["first"]}.xlsx"'
        response["Cache-Control"] = "private, no-store"
        return response

    def link(**params):
        return "?" + urlencode({"period": period, "date": day.isoformat(), **params})

    best = d["products"][0]["total"] if d["products"] else 1
    money_tone = {"cash": ("green", "payments"), "upi": ("violet", "qr_code_2"), "online": ("blue", "credit_card"), "": ("grey", "help")}
    return TemplateResponse(request, "admin/orders/sales.html", {
        **model_admin.admin_site.each_context(request), "title": "Sales report", "d": d,
        "periods": [{"label": label, "on": key == period, "href": link(period=key)} for key, label in PERIODS],
        "prev_href": link(date=(d["first"] - dt.timedelta(days=1)).isoformat()),
        "next_href": link(date=d["end"].isoformat()) if d["end"] <= today else "",
        "now_href": "" if d["first"] <= today < d["end"] else link(date=today.isoformat()),
        "day": day, "today": today, "excel_href": link(download="excel"),
        "kpis": [
            {"label": "Sales", "value": rupees(d["total"]), "icon": "payments", "tone": "green", "note": "Without cancelled orders"},
            {"label": "Orders", "value": d["n"], "icon": "receipt_long", "tone": "blue",
             "note": f"{d['n'] - d['pickups']} delivery, {d['pickups']} pickup"},
            {"label": "Average order", "value": rupees(d["average"]), "icon": "shopping_basket", "tone": "violet", "note": "Sales ÷ orders"},
            {"label": "Cancelled", "value": d["cancelled"], "icon": "cancel", "tone": "red", "note": "Not counted in sales"},
        ],
        "received": [{**r, "tone": money_tone[r["key"]][0], "icon": money_tone[r["key"]][1]} for r in d["received"]],
        "top": [{**p, "pct": max(2, round(p["total"] * 100 / best)) if best else 0} for p in d["products"][:10]],
        "chart": json.dumps({"labels": [b[0] for b in d["bars"]], "datasets": [{
            "label": "Sales (₹)", "data": [float(b[2]) for b in d["bars"]], "backgroundColor": "#c2532b",
            "borderRadius": 6, "maxBarThickness": 42}]}),
        "chart_title": "Sales by hour" if period == "day" else "Sales by day",
    })
