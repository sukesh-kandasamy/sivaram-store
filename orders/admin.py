from django.db.models import Count
from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import action, display

from catalog.admin_ui import icon_text, initials, money, when

from .bills import bill_pdf, label_pdf, pdf_response
from .board import board_view
from .models import Bill, Order, OrderItem, StoreSettings
from .reports import sales_view
from .steps import order_card, step_view, undo_view


def new_orders_badge(request):
    """Sidebar badge: number of orders waiting to be confirmed."""
    n = Order.objects.filter(status=Order.Status.PLACED).count()
    return str(n) if n else ""


class OrderItemInline(TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = ["name", "unit_label", "price", "quantity", "line_total"]
    readonly_fields = fields
    verbose_name_plural = "Items"

    def has_add_permission(self, request, obj=None):
        return False

    @display(description="Line total")
    def line_total(self, obj):
        return f"₹{obj.line_total}"


STATUS_COLOURS = {
    "placed": "warning", "confirmed": "info", "packed": "info", "out_for_delivery": "info",
    "ready_for_pickup": "info", "delivered": "success", "collected": "success", "cancelled": "danger",
}


@admin.register(Order)
class OrderAdmin(ModelAdmin):
    list_display = ["order_header", "status_badge", "customer_header", "fulfilment_icon", "scheduled",
                    "amount", "payment_badge"]
    list_display_links = ["order_header"]
    ordering = ["-created_at"]
    list_filter = ["status", "fulfilment", "payment_status", "payment_method", "scheduled_for", "created_at"]
    search_fields = ["number", "customer_name", "customer_phone", "user__email", "address", "pincode"]
    date_hierarchy = "scheduled_for"
    list_per_page = 50
    inlines = [OrderItemInline]
    actions = ["mark_confirmed", "mark_packed", "mark_out_for_delivery", "mark_ready_for_pickup",
               "mark_completed_cash", "mark_completed_upi", "download_bills", "download_labels", "cancel_orders"]
    change_form_before_template = "admin/orders/order_summary.html"
    list_before_template = "admin/orders/order_list_before.html"
    readonly_fields = ["number", "user", "customer_name", "customer_phone", "address", "pincode", "notes",
                       "fulfilment", "scheduled_for", "payment_method", "subtotal", "delivery_fee", "total",
                       "created_at", "updated_at", "cancelled_at"]
    fieldsets = [
        ("Correct a mistake", {"fields": ["status", ("payment_status", "paid_by")], "classes": ["collapse"],
                               "description": "Normally use the green button above. Change these only to put something right."}),
        ("Customer details", {"fields": ["customer_name", "customer_phone", "user"], "classes": ["collapse"]}),
        ("Delivery / pickup details", {"fields": ["fulfilment", "scheduled_for", "address", "pincode", "notes"], "classes": ["collapse"]}),
        ("Amount details", {"fields": ["number", "payment_method", "subtotal", "delivery_fee", "total"], "classes": ["collapse"]}),
        ("History", {"fields": ["created_at", "updated_at", "cancelled_at"], "classes": ["collapse"]}),
    ]

    def has_add_permission(self, request):
        return False  # orders come from the website

    def has_delete_permission(self, request, obj=None):
        return False  # cancel instead, so sales records and bill numbers stay complete

    def changelist_view(self, request, extra_context=None):
        """The Orders page is the tabbed board; ?view=table (or any table filter) gives the classic table."""
        params = request.GET.copy()
        table = params.pop("view", [""])[0] == "table"
        if request.method == "GET" and not table and not set(params) - {"tab", "q", "page"}:
            if not self.has_view_permission(request):
                raise PermissionDenied
            return board_view(self, request)
        for key in ("tab", "page"):  # ticked orders sent from the board: the table doesn't know these
            params.pop(key, None)
        request.GET = params
        return super().changelist_view(request, {"title": "Orders table", **(extra_context or {})})

    def get_urls(self):
        from django.urls import path

        from .schedule import schedule_view
        view = self.admin_site.admin_view(lambda request: schedule_view(self, request))
        live = self.admin_site.admin_view(self.live_view)
        return [
            path("schedule/", view, name="orders_order_schedule"),
            path("live/", live, name="orders_order_live"),
            path("sales/", self.admin_site.admin_view(lambda request: sales_view(self, request)), name="orders_order_sales"),
            path("step/", self.admin_site.admin_view(lambda request: step_view(self, request)), name="orders_order_step"),
            path("undo/", self.admin_site.admin_view(lambda request: undo_view(self, request)), name="orders_order_undo"),
            path("<int:pk>/bill.pdf", self.admin_site.admin_view(self.bill_view), name="orders_order_bill"),
            path("<int:pk>/label.pdf", self.admin_site.admin_view(self.label_view), name="orders_order_label"),
        ] + super().get_urls()

    # ---------- Bill and bag-label PDFs (orders/bills.py) ----------
    @staticmethod
    def has_bill(order):
        """A cancelled order keeps its numbered GST bill, printed with CANCELLED across it."""
        return order.bill_ready or Bill.objects.filter(order=order).exists()

    def _order_for_pdf(self, request, pk, allowed):
        if not self.has_view_permission(request):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=pk)
        if allowed(order):
            return order, None
        self.message_user(request, "Confirm the order first. Cancelled orders have no bag label.", messages.WARNING)
        return order, redirect(reverse("admin:orders_order_change", args=[pk]))

    def bill_view(self, request, pk):
        order, problem = self._order_for_pdf(request, pk, self.has_bill)
        return problem or pdf_response(bill_pdf([order]), f"bill-{order.number}.pdf")

    def label_view(self, request, pk):
        order, problem = self._order_for_pdf(request, pk, lambda o: o.bill_ready)
        return problem or pdf_response(label_pdf([order]), f"label-{order.number}.pdf")

    def _many(self, request, qs, make, name, allowed):
        orders = [o for o in qs.order_by("scheduled_for", "pk") if allowed(o)]
        skipped = qs.count() - len(orders)
        if skipped:
            self.message_user(request, f"{skipped} order(s) left out of the PDF: not confirmed yet, or cancelled.", messages.WARNING)
        return pdf_response(make(orders), f"{name}-{timezone.localdate():%Y-%m-%d}.pdf") if orders else None

    @action(description="Download bills (PDF)")
    def download_bills(self, request, qs):
        return self._many(request, qs, bill_pdf, "bills", self.has_bill)

    @action(description="Download bag labels (PDF, 8 per page)")
    def download_labels(self, request, qs):
        return self._many(request, qs, label_pdf, "labels", lambda o: o.bill_ready)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        order = (Order.objects.select_related("bill").prefetch_related("items").filter(pk=object_id).first()
                 if str(object_id).isdigit() else None)
        extra = {"gst_ready": bool(StoreSettings.get().gstin), "c": order_card(order) if order else None,
                 "has_gst_bill": getattr(order, "bill", None), "can_change": self.has_change_permission(request)}
        return super().change_view(request, object_id, form_url, {**extra, **(extra_context or {})})

    # Order history steps that become notifications in the admin bell
    NOTIFY = {Order.Status.PLACED: "new", Order.Status.CANCELLED: "cancelled"}

    def live_view(self, request):
        """Live notifications for the admin bell and pop-ups (static/js/admin-orders.js asks every few seconds).

        Each notification is one OrderEvent (an order was placed or cancelled), so ids only go up.
          recent  the latest 15, newest first (the bell's list)
          fresh   with ?after=<id>: the ones after that id, oldest first (these pop up)
          latest  the newest id; waiting: orders still to confirm
        """
        from django.utils.cache import add_never_cache_headers

        from .models import OrderEvent

        if not self.has_view_permission(request):
            return JsonResponse({"error": "forbidden"}, status=403)
        events = (OrderEvent.objects.filter(status__in=self.NOTIFY).select_related("order")
                  .annotate(n_items=Count("order__items")))
        recent = list(events.order_by("-pk")[:15])
        data = {
            "latest": recent[0].pk if recent else 0,
            "waiting": Order.objects.filter(status=Order.Status.PLACED).count(),
            "recent": [self._notice(e) for e in recent],
            "fresh": [],
        }
        try:
            after = int(request.GET.get("after", ""))
        except ValueError:
            after = None
        if after is not None and after < data["latest"]:
            data["fresh"] = [self._notice(e) for e in events.filter(pk__gt=after).order_by("pk")[:10]]
        response = JsonResponse(data)
        add_never_cache_headers(response)
        return response

    def _notice(self, event):
        from django.utils import timezone

        o = event.order
        at = timezone.localtime(o.scheduled_for)
        today = timezone.localdate()
        day = "today" if at.date() == today else ("tomorrow" if (at.date() - today).days == 1 else f"{at:%a %d %b}")
        return {
            "id": event.pk,
            "kind": self.NOTIFY[event.status],
            "at": event.created_at.isoformat(),
            "number": o.number,
            "customer": o.customer_name,
            "phone": o.customer_phone,
            "total": f"₹{o.total:,.0f}" if o.total == o.total.to_integral() else f"₹{o.total:,.2f}",
            "items": event.n_items,
            "type": "Pickup" if o.fulfilment == Order.Fulfilment.PICKUP else "Delivery",
            "when": f"{day}, {at:%I:%M %p}".replace(" 0", " "),
            "url": reverse("admin:orders_order_change", args=[o.pk]),
        }

    @display(description="Status", ordering="status", label=STATUS_COLOURS)
    def status_badge(self, obj):
        return obj.status, obj.get_status_display()

    @display(description="Order", ordering="created_at", header=True)
    def order_header(self, obj):
        return [f"#{obj.number}", f"Placed {when(obj.created_at)}"]

    @display(description="Customer", ordering="customer_name", header=True)
    def customer_header(self, obj):
        return [obj.customer_name, obj.customer_phone, initials(obj.customer_name)]

    @display(description="Type", ordering="fulfilment")
    def fulfilment_icon(self, obj):
        if obj.fulfilment == Order.Fulfilment.PICKUP:
            return icon_text("storefront", "Pickup")
        return icon_text("local_shipping", "Delivery")

    @display(description="Deliver / collect at", ordering="scheduled_for")
    def scheduled(self, obj):
        return icon_text("schedule", when(obj.scheduled_for), muted=True)

    @display(description="Amount", ordering="total")
    def amount(self, obj):
        return money(obj.total)

    @display(description="Payment", ordering="payment_status",
             label={"paid": "success", "pending": "warning", "refunded": "info", "none": "default"})
    def payment_badge(self, obj):
        if obj.status == Order.Status.CANCELLED and obj.payment_status == Order.PaymentStatus.PENDING:
            return "none", "No payment"
        method = "Cash/UPI" if obj.payment_method == Order.Payment.COD else obj.get_payment_method_display()
        return obj.payment_status, f"{obj.get_paid_by_display() or method} · {obj.get_payment_status_display()}"

    def save_model(self, request, obj, form, change):
        """Changing status to Cancelled here also puts the items back in stock."""
        if change and "status" in form.changed_data and obj.status == Order.Status.CANCELLED:
            old = Order.objects.get(pk=obj.pk)
            obj.status = old.status
            super().save_model(request, obj, form, change)
            obj.cancel()
            self.message_user(request, f"Order {obj.number} cancelled and stock restored.", messages.SUCCESS)
            return
        super().save_model(request, obj, form, change)

    def _set_status(self, request, queryset, status, allowed_from):
        n = 0
        for order in queryset:
            if order.status in allowed_from:
                order.status = status
                order.save(update_fields=["status", "updated_at"])
                n += 1
        skipped = queryset.count() - n
        msg = f"{n} order(s) marked “{Order.Status(status).label}”."
        if skipped:
            msg += f" {skipped} skipped (not at the right step)."
        self.message_user(request, msg, messages.SUCCESS if n else messages.WARNING)

    S = Order.Status

    @action(description="Mark as Confirmed")
    def mark_confirmed(self, request, qs):
        self._set_status(request, qs, self.S.CONFIRMED, {self.S.PLACED})

    @action(description="Mark as Packed")
    def mark_packed(self, request, qs):
        self._set_status(request, qs, self.S.PACKED, {self.S.PLACED, self.S.CONFIRMED})

    @action(description="Mark as Out for delivery (delivery orders)")
    def mark_out_for_delivery(self, request, qs):
        self._set_status(request, qs.filter(fulfilment=Order.Fulfilment.DELIVERY), self.S.OUT_FOR_DELIVERY,
                         {self.S.CONFIRMED, self.S.PACKED})

    @action(description="Mark as Ready for pickup (pickup orders)")
    def mark_ready_for_pickup(self, request, qs):
        self._set_status(request, qs.filter(fulfilment=Order.Fulfilment.PICKUP), self.S.READY_FOR_PICKUP,
                         {self.S.CONFIRMED, self.S.PACKED})

    def _finish(self, request, qs, paid_by):
        n = 0
        for order in qs.exclude(status__in=Order.FINISHED):
            order.status = self.S.DELIVERED if order.fulfilment == Order.Fulfilment.DELIVERY else self.S.COLLECTED
            if order.payment_status == Order.PaymentStatus.PENDING:
                order.payment_status, order.paid_by = Order.PaymentStatus.PAID, paid_by
            order.save(update_fields=["status", "payment_status", "updated_at"])
            n += 1
        self.message_user(request, f"{n} order(s) completed.", messages.SUCCESS if n else messages.WARNING)

    @action(description="Delivered / Collected, paid in cash")
    def mark_completed_cash(self, request, qs):
        self._finish(request, qs, Order.PaidBy.CASH)

    @action(description="Delivered / Collected, paid by UPI")
    def mark_completed_upi(self, request, qs):
        self._finish(request, qs, Order.PaidBy.UPI)

    @action(description="Cancel orders (restore stock)")
    def cancel_orders(self, request, qs):
        n = sum(1 for order in qs if order.cancel())
        self.message_user(request, f"{n} order(s) cancelled, stock restored.", messages.SUCCESS)


class StoreSettingsForm(forms.ModelForm):
    """Plain words for the settings page."""
    class Meta:
        model = StoreSettings
        fields = "__all__"
        labels = {
            "accepting_orders": "Take online orders", "closed_message": "Message while closed",
            "delivery_enabled": "Home delivery", "pickup_enabled": "Store pickup",
            "delivery_charge": "Delivery fee (₹)", "free_delivery_above": "Free delivery from (₹)",
            "min_order_value": "Smallest order (₹)", "serviceable_pincodes": "Pincodes you deliver to",
            "opening_time": "First delivery / pickup", "closing_time": "Last delivery / pickup",
            "min_prep_minutes": "Time needed to get an order ready (minutes)",
            "max_days_ahead": "How many days ahead customers can choose",
            "delivery_gap_minutes": "Time for one delivery (minutes)",
        }
        help_texts = {
            "accepting_orders": "Same as the switch on the dashboard. Switch off for holidays.",
            "closed_message": "Customers see this when the shop is closed.",
            "delivery_enabled": "Switch off when nobody can deliver.",
            "pickup_enabled": "Customers collect the order from the shop.",
            "delivery_charge": "Added to orders below the free delivery amount.",
            "free_delivery_above": "Orders of this amount or more have no delivery fee.",
            "min_order_value": "Customers can't order for less than this.",
            "serviceable_pincodes": "Put commas or spaces between them, for example 641022, 641006. Empty = deliver anywhere.",
            "opening_time": "The earliest time a customer can choose.",
            "closing_time": "The latest time a customer can choose.",
            "min_prep_minutes": "60 means an order placed at 5:00 can be delivered from 6:00.",
            "max_days_ahead": "0 = today only, 1 = today and tomorrow.",
            "delivery_gap_minutes": "Two home deliveries are never booked closer than this. 0 = no limit.",
        }


@admin.register(StoreSettings)
class StoreSettingsAdmin(ModelAdmin):
    form = StoreSettingsForm
    fieldsets = [
        ("Open / closed", {"classes": ["tab"], "fields": ["accepting_orders", "closed_message", "delivery_enabled", "pickup_enabled"]}),
        ("Delivery", {"classes": ["tab"], "fields": ["delivery_charge", "free_delivery_above", "min_order_value", "serviceable_pincodes"]}),
        ("Timings", {"classes": ["tab"], "fields": ["opening_time", "closing_time", "min_prep_minutes", "max_days_ahead", "delivery_gap_minutes"]}),
        ("Bills & GST", {"classes": ["tab"],
                         "fields": ["legal_name", "bill_address", "bill_phone", "gstin", "delivery_gst_rate", "delivery_sac"],
                         "description": "Printed on the PDF bills. With a GST number, each confirmed order gets the next bill "
                                        "number. Ask your accountant to check the GST % and HSN code of every product first."}),
    ]

    def get_urls(self):
        from django.urls import path
        return [path("open/", self.admin_site.admin_view(self.open_view), name="orders_storesettings_open")] + super().get_urls()

    def open_view(self, request):
        """The open / closed switch on the dashboard."""
        if not self.has_change_permission(request):
            return JsonResponse({"ok": False, "message": "Only the owner can open or close the shop."}, status=403)
        if request.method != "POST":
            return JsonResponse({"ok": False, "message": "Use the switch on the dashboard."}, status=405)
        is_open = request.POST.get("open") == "1"
        StoreSettings.get()  # make sure the row exists
        StoreSettings.objects.update(accepting_orders=is_open)
        return JsonResponse({"ok": True, "message": "The shop is open. Customers can order." if is_open
                             else "The shop is closed. Customers can't order until you open it."})

    def has_add_permission(self, request):
        return not StoreSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = StoreSettings.get()
        return redirect(reverse("admin:orders_storesettings_change", args=[obj.pk]))
