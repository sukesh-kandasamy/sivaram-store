"""Create sample orders so the dashboard and order pages have something to show.

    python manage.py seed_demo_orders          # add ~25 demo orders over the last 7 days
    python manage.py seed_demo_orders --clear  # remove them again (and the demo customers)

Demo customers have phone numbers starting 90000000 and the note "DEMO ORDER".
Stock is not changed. Never run this on the live shop.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Profile
from catalog.models import Product
from orders.models import Order, OrderEvent, StoreSettings

NOTE = "DEMO ORDER"
NAMES = ["Lakshmi R", "Arun Kumar", "Priya S", "Karthik M", "Divya N", "Suresh B", "Meena V", "Ravi T"]


class Command(BaseCommand):
    help = "Add (or --clear) demo orders for showing the dashboard. Not for the live shop."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove demo orders and demo customers")

    @transaction.atomic
    def handle(self, *args, clear=False, **opts):
        if not settings.DEBUG:
            raise CommandError("Demo orders can only be added on a test copy (DEBUG=1).")
        demo_users = User.objects.filter(username__startswith="90000000")
        if clear:
            n = Order.objects.filter(notes=NOTE).delete()[0]
            demo_users.delete()
            self.stdout.write(self.style.SUCCESS(f"Removed demo orders and customers ({n} rows)."))
            return

        products = list(Product.objects.visible())
        if not products:
            raise CommandError("No products yet: run seed_catalog first.")
        store = StoreSettings.get()
        rng = random.Random(7)
        customers = []
        for i, name in enumerate(NAMES):
            phone = f"900000001{i}"
            first, _, last = name.partition(" ")
            user, created = User.objects.get_or_create(username=phone, defaults={"first_name": first, "last_name": last})
            if created:
                user.set_unusable_password()
                user.save()
                Profile.objects.create(user=user, phone=phone)
            customers.append(user)

        now = timezone.now()
        made = 0
        for day in range(6, -1, -1):
            for _ in range(rng.randint(2, 5)):
                user = rng.choice(customers)
                created = now - timedelta(days=day, hours=rng.randint(0, 9), minutes=rng.randint(0, 59))
                if created > now:
                    created = now - timedelta(minutes=5)
                pickup = rng.random() < 0.3
                if day > 0:
                    status = rng.choice(["delivered", "delivered", "collected", "delivered", "cancelled"])
                else:
                    status = rng.choice(["placed", "placed", "confirmed", "packed", "out_for_delivery", "delivered"])
                if pickup and status in ("delivered", "out_for_delivery"):
                    status = "collected" if status == "delivered" else "ready_for_pickup"
                if not pickup and status == "collected":
                    status = "delivered"
                lines = rng.sample(products, k=rng.randint(2, 5))
                subtotal = Decimal("0")
                items = []
                for p in lines:
                    q = rng.randint(1, 3)
                    subtotal += p.price * q
                    items.append((p, q))
                fee = Decimal("0") if pickup else store.delivery_fee(subtotal)
                order = Order.objects.create(
                    user=user, status=status,
                    fulfilment="pickup" if pickup else "delivery",
                    scheduled_for=created + timedelta(hours=rng.randint(1, 5)),
                    customer_name=user.get_full_name(), customer_phone=user.username,
                    address="" if pickup else f"No. {rng.randint(1, 80)}, {rng.choice(['Gandhi Nagar', 'Anna Street', 'Temple Road'])}, Chennai - 600001",
                    pincode="" if pickup else "600001", notes=NOTE,
                    payment_method="at_store" if pickup else "cod",
                    payment_status="paid" if status in ("delivered", "collected") else "pending",
                    subtotal=subtotal, delivery_fee=fee, total=subtotal + fee,
                    cancelled_at=created + timedelta(minutes=20) if status == "cancelled" else None,
                )
                for p, q in items:
                    order.items.create(product=p, name=p.name, unit_label=p.unit_label, price=p.price, quantity=q)
                Order.objects.filter(pk=order.pk).update(created_at=created)
                # A believable history: one step every ~20 minutes up to the current status
                OrderEvent.objects.filter(order=order).delete()
                flow = [s.value for s in [Order.Status.PLACED, Order.Status.CONFIRMED, Order.Status.PACKED]]
                flow += ["ready_for_pickup", "collected"] if pickup else ["out_for_delivery", "delivered"]
                reached = flow[: flow.index(status) + 1] if status in flow else ["placed", "cancelled"]
                for n, st in enumerate(reached):
                    OrderEvent.objects.create(order=order, status=st, created_at=created + timedelta(minutes=20 * n))
                made += 1
        self.stdout.write(self.style.SUCCESS(f"Added {made} demo orders. Remove them with: manage.py seed_demo_orders --clear"))
