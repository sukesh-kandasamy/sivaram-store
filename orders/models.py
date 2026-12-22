import datetime as dt
import re
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import IntegrityError, models, transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from django.utils import dateformat
from django.utils.translation import gettext as _, gettext_lazy, pgettext

from .gst import STATES, validate_gstin

SLOT_BUSY = gettext_lazy("Our delivery person is busy with another order around then.")


class StoreSettings(models.Model):
    """One row of shop-wide ordering rules, editable in the management panel."""
    accepting_orders = models.BooleanField(default=True, help_text="Untick to pause online orders (e.g. on holidays).")
    closed_message = models.CharField(max_length=200, blank=True, default="We're not taking online orders right now. Please call the shop.")
    delivery_enabled = models.BooleanField("home delivery", default=True)
    pickup_enabled = models.BooleanField("store pickup", default=True)

    delivery_charge = models.DecimalField("delivery charge (₹)", max_digits=8, decimal_places=2, default=Decimal("30"))
    free_delivery_above = models.DecimalField("free delivery from (₹)", max_digits=8, decimal_places=2, default=Decimal("300"),
                                              help_text="Orders of this value or more get free delivery.")
    min_order_value = models.DecimalField("minimum order (₹)", max_digits=8, decimal_places=2, default=Decimal("100"))
    serviceable_pincodes = models.TextField(
        blank=True, help_text="Pincodes you deliver to (within 5 km), separated by commas or spaces. "
                              "Leave empty to accept any pincode.")

    opening_time = models.TimeField("delivery / pickup from", default=dt.time(8, 0))
    closing_time = models.TimeField("delivery / pickup until", default=dt.time(21, 0))
    min_prep_minutes = models.PositiveIntegerField("minimum preparation time (minutes)", default=60,
                                                   help_text="Earliest delivery/pickup time after ordering.")
    max_days_ahead = models.PositiveIntegerField(
        "order up to (days ahead)", default=1,
        help_text="1 = customers can choose today or tomorrow. 2 = up to the day after tomorrow, and so on.")
    delivery_gap_minutes = models.PositiveIntegerField(
        "time per delivery (minutes)", default=20,
        help_text="One delivery at a time: a new home delivery must be at least this many minutes "
                  "before or after any other booked delivery. Set 0 to turn this off.")

    # Printed on bills (orders/bills.py)
    legal_name = models.CharField("shop name on bills", max_length=120, blank=True,
                                  help_text="As written on your GST certificate. Leave empty to use the website name.")
    bill_address = models.TextField("shop address on bills", max_length=300, blank=True)
    bill_phone = models.CharField("shop phone on bills", max_length=30, blank=True)
    gstin = models.CharField("GST number (GSTIN)", max_length=15, blank=True, validators=[validate_gstin],
                             help_text="15 characters. Until this is filled in, bills are simple bills without tax details.")
    delivery_gst_rate = models.DecimalField(
        "GST % inside the delivery fee", max_digits=4, decimal_places=2, default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Ask your accountant. The customer still pays the same fee; this only changes the tax shown on the bill.")
    delivery_sac = models.CharField("SAC code for delivery", max_length=6, blank=True,
                                    validators=[RegexValidator(r"^(\d{4}|\d{6})$", "A SAC code has 4 or 6 digits.")],
                                    help_text="Only needed if the delivery fee has GST.")

    class Meta:
        verbose_name = verbose_name_plural = "store settings"

    def clean(self):
        if self.gstin and not self.bill_address.strip():
            raise ValidationError({"bill_address": "A GST bill must show the shop's address."})

    def __str__(self):
        return "Store settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        self.gstin = self.gstin.upper()
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def pincodes(self):
        return set(re.findall(r"\d{6}", self.serviceable_pincodes or ""))

    def delivers_to(self, pincode):
        codes = self.pincodes()
        return not codes or pincode in codes

    def delivery_fee(self, subtotal):
        return Decimal("0") if subtotal >= self.free_delivery_above else self.delivery_charge

    # ---- time slots ----
    def earliest_slot(self, now=None):
        """Earliest allowed delivery/pickup datetime (aware, local time)."""
        now = timezone.localtime(now)
        tz = now.tzinfo
        earliest = now + dt.timedelta(minutes=self.min_prep_minutes)
        open_at = earliest.replace(hour=self.opening_time.hour, minute=self.opening_time.minute, second=0, microsecond=0)
        close_at = earliest.replace(hour=self.closing_time.hour, minute=self.closing_time.minute, second=0, microsecond=0)
        if earliest < open_at:
            earliest = open_at
        elif earliest > close_at:
            nxt = (earliest + dt.timedelta(days=1)).date()
            earliest = dt.datetime.combine(nxt, self.opening_time, tzinfo=tz)
        # round up to the next 5 minutes
        extra = (-earliest.minute) % 5
        earliest = (earliest + dt.timedelta(minutes=extra)).replace(second=0, microsecond=0)
        return earliest

    def available_dates(self, now=None):
        first = self.earliest_slot(now).date()
        last = timezone.localdate(now) + dt.timedelta(days=self.max_days_ahead)
        days = []
        d = first
        while d <= last:
            days.append(d)
            d += dt.timedelta(days=1)
        return days or [first]

    # ---------- One delivery at a time ----------
    def booked_deliveries(self, day, exclude=None):
        """Local times of home deliveries already booked on `day` (cancelled ones free their slot)."""
        tz = timezone.get_current_timezone()
        start = dt.datetime.combine(day, dt.time.min, tzinfo=tz)
        qs = (Order.objects.filter(fulfilment=Order.Fulfilment.DELIVERY,
                                   scheduled_for__gte=start - dt.timedelta(hours=1),
                                   scheduled_for__lt=start + dt.timedelta(days=1, hours=1))
              .exclude(status=Order.Status.CANCELLED))
        if exclude:
            qs = qs.exclude(pk=exclude)
        return sorted(timezone.localtime(t) for t in qs.values_list("scheduled_for", flat=True))

    def _clash(self, when, booked):
        """The booked time that `when` is too close to, or None."""
        gap = dt.timedelta(minutes=self.delivery_gap_minutes)
        return next((b for b in booked if abs(when - b) < gap), None) if gap else None

    def next_free_delivery(self, when, booked=None):
        """First time at or after `when` with no delivery clash (may run past closing time)."""
        booked = self.booked_deliveries(timezone.localtime(when).date()) if booked is None else booked
        when = timezone.localtime(when)
        for _ in range(500):
            b = self._clash(when, booked)
            if not b:
                return when
            when = b + dt.timedelta(minutes=self.delivery_gap_minutes)
        return when

    def slot_board(self, day, fulfilment, now=None):
        """Time chips for one day: free times (one every `gap` minutes, skipping booked deliveries)
        plus the booked delivery times shown greyed out. Returns
        {"free": n, "parts": [(name, [{"value", "label", "booked", "earliest"}...]), ...]}."""
        tz = timezone.get_current_timezone()
        step = dt.timedelta(minutes=self.delivery_gap_minutes or 20)
        open_at = dt.datetime.combine(day, self.opening_time, tzinfo=tz)
        close_at = dt.datetime.combine(day, self.closing_time, tzinfo=tz)
        first = max(open_at, self.earliest_slot(now))
        is_delivery = fulfilment == Order.Fulfilment.DELIVERY
        booked = self.booked_deliveries(day) if is_delivery else []

        slots, t = [], first
        while t <= close_at:
            b = self._clash(t, booked) if is_delivery else None
            if b:
                t = b + dt.timedelta(minutes=self.delivery_gap_minutes)
                t += dt.timedelta(minutes=(-t.minute) % 5)  # keep to 5-minute marks
                continue
            slots.append({"at": t, "booked": False})
            t += step
        for b in booked:
            if first <= b <= close_at:
                slots.append({"at": b, "booked": True})
        slots.sort(key=lambda x: x["at"])

        parts = {"Morning": [], "Afternoon": [], "Evening": []}
        seen_free = False
        for x in slots:
            at = x["at"]
            part = "Morning" if at.hour < 12 else "Afternoon" if at.hour < 17 else "Evening"
            parts[part].append({"value": at.strftime("%H:%M"), "label": at.strftime("%I:%M %p").lstrip("0"),
                                "booked": x["booked"], "earliest": not x["booked"] and not seen_free})
            seen_free = seen_free or not x["booked"]
        return {"free": sum(not x["booked"] for x in slots),
                "parts": [(name, items) for name, items in parts.items() if items]}

    def validate_slot(self, when, now=None, fulfilment=None, exclude=None):
        """Return an error message, or '' if `when` (aware) is an allowed time."""
        local = timezone.localtime(when)
        if local < self.earliest_slot(now):
            earliest = timezone.localtime(self.earliest_slot(now))
            return _("Please choose a time after %(time)s.") % {"time": dateformat.format(earliest, "j M, g:i A")}
        if not (self.opening_time <= local.time() <= self.closing_time):
            return _("Please choose a time between %(start)s and %(end)s.") % {
                "start": f"{self.opening_time:%I:%M %p}", "end": f"{self.closing_time:%I:%M %p}"}
        if local.date() > timezone.localdate(now) + dt.timedelta(days=self.max_days_ahead):
            if self.max_days_ahead <= 1:
                return _("You can choose today or tomorrow only.")
            return _("You can order up to %(days)s days ahead.") % {"days": self.max_days_ahead}
        if fulfilment == Order.Fulfilment.DELIVERY and self.delivery_gap_minutes:
            booked = self.booked_deliveries(local.date(), exclude=exclude)
            if self._clash(local, booked):
                nxt = self.next_free_delivery(local, booked)
                close_at = local.replace(hour=self.closing_time.hour, minute=self.closing_time.minute)
                hint = (_("The next free time is %(time)s.") % {"time": f"{nxt:%I:%M %p}".lstrip("0")}
                        if nxt <= close_at else _("Please choose another day."))
                return f"{SLOT_BUSY} {hint}"
        return ""


class Order(models.Model):
    class Status(models.TextChoices):
        PLACED = "placed", gettext_lazy("Order placed")
        CONFIRMED = "confirmed", gettext_lazy("Confirmed")
        PACKED = "packed", gettext_lazy("Packed")
        OUT_FOR_DELIVERY = "out_for_delivery", gettext_lazy("Out for delivery")
        READY_FOR_PICKUP = "ready_for_pickup", gettext_lazy("Ready for pickup")
        DELIVERED = "delivered", gettext_lazy("Delivered")
        COLLECTED = "collected", gettext_lazy("Collected")
        CANCELLED = "cancelled", gettext_lazy("Cancelled")

    class Fulfilment(models.TextChoices):
        DELIVERY = "delivery", gettext_lazy("Home delivery")
        PICKUP = "pickup", gettext_lazy("Store pickup")

    class Payment(models.TextChoices):
        COD = "cod", gettext_lazy("Cash on delivery")
        AT_STORE = "at_store", gettext_lazy("Pay at shop")
        ONLINE = "online", gettext_lazy("Online payment")

    class PaymentStatus(models.TextChoices):
        PENDING = "pending", gettext_lazy("Not paid yet")
        PAID = "paid", gettext_lazy("Paid")
        REFUNDED = "refunded", gettext_lazy("Refunded")

    class PaidBy(models.TextChoices):  # admin only, so not translated
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"

    CANCELLABLE = {Status.PLACED, Status.CONFIRMED}
    FINISHED = {Status.DELIVERED, Status.COLLECTED, Status.CANCELLED}

    number = models.CharField(max_length=20, unique=True, blank=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLACED)
    fulfilment = models.CharField("delivery or pickup", max_length=10, choices=Fulfilment.choices)
    scheduled_for = models.DateTimeField("delivery / pickup time")

    # Snapshot of who/where, so later profile edits don't change past orders
    customer_name = models.CharField(max_length=100)
    customer_phone = models.CharField(max_length=10)
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    notes = models.CharField("note for the shop", max_length=300, blank=True)

    payment_method = models.CharField(max_length=10, choices=Payment.choices)
    payment_status = models.CharField(max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)
    paid_by = models.CharField("paid by", max_length=10, choices=PaidBy.choices, blank=True,
                               help_text="How the customer paid the shop. Used in the sales report.")
    paid_at = models.DateTimeField(null=True, blank=True, editable=False)

    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    delivery_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=10, decimal_places=2)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "scheduled_for"])]
        permissions = [("view_sales", "Can see sales totals and the sales report")]

    def __str__(self):
        return f"Order {self.number}"

    @classmethod
    def from_db(cls, db, field_names, values):
        obj = super().from_db(db, field_names, values)
        obj._saved_status = obj.__dict__.get("status")
        return obj

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        # paid_at follows the payment status; "not paid yet" has no time or method
        if self.payment_status == self.PaymentStatus.PAID:
            self.paid_at = self.paid_at or timezone.now()
        elif self.payment_status == self.PaymentStatus.PENDING:
            self.paid_at, self.paid_by = None, ""
        fields = kwargs.get("update_fields")
        if fields is not None and "payment_status" in fields:
            kwargs["update_fields"] = {*fields, "paid_at", "paid_by"}
        super().save(*args, **kwargs)
        if not self.number:
            self.number = f"CM{timezone.localtime(self.created_at):%y%m%d}{self.pk:04d}"
            Order.objects.filter(pk=self.pk).update(number=self.number)
        # Keep a small history so customers see when each step happened
        if is_new or getattr(self, "_saved_status", self.status) != self.status:
            event = OrderEvent.objects.create(order=self, status=self.status,
                                              by_customer=is_new or getattr(self, "_by_customer", False))
            if not event.by_customer and self.user_id:
                from .push import notify_event
                notify_event(event)  # phone/desktop alert, sent once this save is committed
        self._saved_status = self.status
        if self.bill_ready:
            Bill.issue(self)  # GST bills are numbered in the order they are confirmed

    def get_absolute_url(self):
        return reverse("orders:detail", args=[self.number])

    @property
    def item_count(self):
        return sum(i.quantity for i in self.items.all())

    @property
    def can_cancel(self):
        return self.status in self.CANCELLABLE

    @property
    def bill_ready(self):
        """The bill can be downloaded once the shop has accepted the order."""
        return self.status not in {self.Status.PLACED, self.Status.CANCELLED}

    @property
    def is_active(self):
        return self.status not in self.FINISHED

    STEP_ICONS = {
        "placed": "receipt", "confirmed": "thumb", "packed": "package", "out_for_delivery": "truck",
        "ready_for_pickup": "store", "delivered": "home", "collected": "bag", "cancelled": "x",
    }
    STEP_HINTS = {
        "placed": gettext_lazy("We've received your order"), "confirmed": gettext_lazy("The shop has accepted it"),
        "packed": gettext_lazy("Your items are packed"), "out_for_delivery": gettext_lazy("On the way to you"),
        "ready_for_pickup": gettext_lazy("Come and collect it"), "delivered": gettext_lazy("Enjoy your groceries!"),
        "collected": gettext_lazy("Thanks for shopping with us"),
    }

    def steps(self):
        """Tracking steps: list of dicts with label, state (done/current/todo), icon, hint and time (if reached)."""
        flow = [self.Status.PLACED, self.Status.CONFIRMED, self.Status.PACKED]
        if self.fulfilment == self.Fulfilment.DELIVERY:
            flow += [self.Status.OUT_FOR_DELIVERY, self.Status.DELIVERED]
        else:
            flow += [self.Status.READY_FOR_PICKUP, self.Status.COLLECTED]
        if self.status not in flow:
            return []
        times = {}
        for e in self.events.all():  # earliest time each status was reached
            times.setdefault(e.status, e.created_at)
        times.setdefault(self.Status.PLACED, self.created_at)
        current = flow.index(self.status)
        last = len(flow) - 1
        out = []
        for i, s in enumerate(flow):
            state = "done" if i < current or (i == current == last) else "current" if i == current else "todo"
            out.append({"label": s.label, "state": state, "icon": self.STEP_ICONS[s], "hint": self.STEP_HINTS[s],
                        "at": times.get(s) if state != "todo" else None})
        return out

    @transaction.atomic
    def cancel(self, by_customer=False):
        """Cancel and put the items back in stock. Safe to call twice."""
        from catalog.models import Product
        locked = Order.objects.select_for_update().get(pk=self.pk)
        if locked.status == self.Status.CANCELLED:
            return False
        for item in locked.items.all():
            if item.product_id:
                Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
        locked.status = self.Status.CANCELLED
        locked.cancelled_at = timezone.now()
        locked._by_customer = by_customer  # the customer isn't told about their own cancellation
        locked.save(update_fields=["status", "cancelled_at", "updated_at"])
        self.status, self.cancelled_at = locked.status, locked.cancelled_at
        return True


class OrderEvent(models.Model):
    """One line of an order's history: it reached this status at this time."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=20, choices=Order.Status.choices)
    created_at = models.DateTimeField(default=timezone.now)
    # True when the customer did this step themselves (placed or cancelled the order): no notification for it
    by_customer = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at", "pk"]

    # What the customer's notification bell says for each step the shop makes
    NOTICES = {
        "confirmed": gettext_lazy("The shop has confirmed your order."),
        "packed": gettext_lazy("Your order is packed and ready."),
        "out_for_delivery": gettext_lazy("Your order is on its way to you."),
        "ready_for_pickup": gettext_lazy("Your order is ready. Come and collect it."),
        "delivered": gettext_lazy("Your order has been delivered. Enjoy!"),
        "collected": gettext_lazy("You've collected your order. Thank you!"),
        "cancelled": gettext_lazy("The shop has cancelled your order. Please call us if you have questions."),
        "placed": gettext_lazy("We've received your order."),
    }

    @property
    def notice(self):
        return self.NOTICES.get(self.status, self.get_status_display())

    def __str__(self):
        return f"{self.order.number}: {self.get_status_display()}"


class PushSubscription(models.Model):
    """One phone or computer where a customer turned on order alerts (Web Push, see orders/push.py)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    # The browser's push address and keys, exactly as it gave them
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    # Alerts are written in the language the customer was using when they turned them on
    language = models.CharField(max_length=10, default="en")
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.user} · {self.endpoint[:40]}…"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    name = models.CharField(max_length=200)
    unit_label = models.CharField(max_length=40)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    # Copied from the product when ordering, so later changes don't alter old bills
    gst_rate = models.DecimalField("GST %", max_digits=4, decimal_places=2, default=Decimal("0"))
    hsn_code = models.CharField("HSN code", max_length=8, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.quantity} × {self.name}"

    @property
    def local_name(self):
        """Name in the customer's language (the product's Tamil name when it still exists)."""
        return self.product.local_name if self.product_id and self.product else self.name

    @property
    def local_unit(self):
        """The saved pack size ("500 g") with the unit word in the customer's language."""
        size, _, word = self.unit_label.partition(" ")
        return f"{size} {pgettext('unit', word)}" if word else self.unit_label

    @property
    def line_total(self):
        return self.price * self.quantity


class Bill(models.Model):
    """A numbered GST bill for one order. Never edited or deleted: GST numbers must run without gaps.

    Numbers restart every financial year (1 April): MF/26-27/0001, MF/26-27/0002...
    The shop's details are copied here, so changing Store settings later doesn't alter old bills.
    """
    PREFIX = "MF"

    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="bill")
    year = models.CharField("financial year", max_length=5)
    serial = models.PositiveIntegerField()
    issued_at = models.DateTimeField(default=timezone.now)

    seller_name = models.CharField(max_length=120)
    seller_address = models.TextField()
    seller_phone = models.CharField(max_length=30, blank=True)
    gstin = models.CharField(max_length=15)
    delivery_gst_rate = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("0"))
    delivery_sac = models.CharField(max_length=6, blank=True)

    class Meta:
        ordering = ["-year", "-serial"]
        constraints = [models.UniqueConstraint(fields=["year", "serial"], name="one_bill_per_number")]

    def __str__(self):
        return self.number

    @property
    def number(self):
        return f"{self.PREFIX}/{self.year}/{self.serial:04d}"

    @property
    def state(self):
        code = self.gstin[:2]
        return f"{STATES.get(code, '')} ({code})"

    @classmethod
    def issue(cls, order):
        """The order's bill, numbered now if it has none. None while the shop has no GST number."""
        bill = cls.objects.filter(order=order).first()
        store = StoreSettings.get()
        if bill or not store.gstin:
            return bill
        now = timezone.now()
        day = timezone.localdate(now)
        start = day.year if day.month >= 4 else day.year - 1
        year = f"{start % 100:02d}-{(start + 1) % 100:02d}"
        for attempt in range(5):  # two orders confirmed at the same moment: the second takes the next number
            last = cls.objects.filter(year=year).aggregate(n=models.Max("serial"))["n"] or 0
            try:
                with transaction.atomic():
                    return cls.objects.create(
                        order=order, year=year, serial=last + 1, issued_at=now,
                        seller_name=store.legal_name or settings.STORE_NAME, seller_address=store.bill_address,
                        seller_phone=store.bill_phone or settings.STORE_PHONE, gstin=store.gstin,
                        delivery_gst_rate=store.delivery_gst_rate, delivery_sac=store.delivery_sac)
            except IntegrityError:
                bill = cls.objects.filter(order=order).first()
                if bill:
                    return bill
        raise RuntimeError("Could not number the bill. Please try again.")
