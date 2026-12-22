"""The admin's Orders page: tabs by stage, one next-step button per order.

It is the first page of the Orders menu (OrderAdmin.changelist_view). The classic table with
filters is still there at ?view=table."""
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.template.response import TemplateResponse
from django.urls import reverse

from .models import Order
from .steps import order_card

S = Order.Status
TABS = [  # key, label, icon, statuses, order, message when empty
    ("new", "New", "fiber_new", [S.PLACED], "scheduled_for", "No new orders. They appear here by themselves."),
    ("packing", "Packing", "inventory_2", [S.CONFIRMED, S.PACKED], "scheduled_for", "Nothing to pack right now."),
    ("going", "On the way / ready", "local_shipping", [S.OUT_FOR_DELIVERY, S.READY_FOR_PICKUP], "scheduled_for",
     "No orders on the way or waiting for pickup."),
    ("done", "Done", "task_alt", [S.DELIVERED, S.COLLECTED], "-updated_at", "No finished orders yet."),
    ("cancelled", "Cancelled", "cancel", [S.CANCELLED], "-updated_at", "No cancelled orders."),
    ("all", "All", "list", None, "-created_at", "No orders yet."),
]
WORK_TABS = ("new", "packing", "going")
PER_PAGE = 25


def board_view(model_admin, request):
    counts = dict(Order.objects.order_by().values_list("status").annotate(n=Count("pk")))
    totals = {t[0]: sum(counts.get(s, 0) for s in (t[3] or S.values)) for t in TABS}
    tab, q = request.GET.get("tab", ""), request.GET.get("q", "").strip()
    if q:
        tab = "all"  # a search looks through every order
    if tab not in totals:
        tab = next((t for t in WORK_TABS if totals[t]), "new")  # open where there is work to do
    _key, _label, _icon, statuses, order_by, empty = next(t for t in TABS if t[0] == tab)

    qs = Order.objects.select_related("bill").prefetch_related("items").order_by(order_by, "-pk")
    if statuses:
        qs = qs.filter(status__in=statuses)
    if q:
        term = q.lstrip("#")
        qs = qs.filter(Q(number__icontains=term) | Q(customer_name__icontains=term) |
                       Q(customer_phone__icontains=term.replace(" ", "")) | Q(address__icontains=term))
        empty = f"No order matches “{q}”. Try a name, mobile number or order number."
    page = Paginator(qs, PER_PAGE).get_page(request.GET.get("page"))
    base = reverse("admin:orders_order_changelist")

    def link(number):
        params = {"tab": tab, "q": q, "page": number if number > 1 else ""}
        return f"{base}?{urlencode({k: v for k, v in params.items() if v})}"

    return TemplateResponse(request, "admin/orders/board.html", {
        **model_admin.admin_site.each_context(request),
        "title": "Orders", "base": base, "q": q, "tab": tab, "empty": empty,
        "tabs": [{"key": t[0], "label": t[1], "icon": t[2], "n": totals[t[0]], "on": t[0] == tab and not q,
                  "href": f"{base}?tab={t[0]}"} for t in TABS],
        "cards": [order_card(o) for o in page], "page": page, "here": link(page.number),
        "prev_href": link(page.previous_page_number()) if page.has_previous() else "",
        "next_href": link(page.next_page_number()) if page.has_next() else "",
        "can_change": model_admin.has_change_permission(request),
    })
