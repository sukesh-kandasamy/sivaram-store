import datetime as dt
import json
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Address
from accounts.tests import make_customer
from catalog.models import Category, Product

from .bills import bill_data, bill_pdf, label_pdf
from .gst import split_tax, validate_gstin
from .models import Bill, Order, OrderItem, PushSubscription, StoreSettings

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
# A fixed "now": Monday 15 Dec 2026, 10:00 India time
NOW = timezone.make_aware(dt.datetime(2026, 12, 15, 10, 0))


def product(name="Tomato", price="50", stock="10", **kw):
    cat, _ = Category.objects.get_or_create(name="Vegetables")
    return Product.objects.create(category=cat, name=name, price=Decimal(price), stock=Decimal(stock), **kw)


class CartTests(TestCase):
    def setUp(self):
        self.tomato = product(stock="3")
        self.url = reverse("orders:cart_update")

    def test_add_increase_decrease_ajax(self):
        r = self.client.post(self.url, {"product": self.tomato.pk, "action": "add"}, **AJAX).json()
        self.assertEqual((r["qty"], r["count"], r["subtotal"]), (1, 1, "₹50"))
        self.assertIn("Remove one Tomato", r["control"])
        self.client.post(self.url, {"product": self.tomato.pk, "action": "inc"}, **AJAX)
        r = self.client.post(self.url, {"product": self.tomato.pk, "action": "dec"}, **AJAX).json()
        self.assertEqual(r["qty"], 1)

    def test_cannot_exceed_stock(self):
        for _ in range(5):
            r = self.client.post(self.url, {"product": self.tomato.pk, "action": "inc"}, **AJAX).json()
        self.assertEqual(r["qty"], 3)
        self.assertEqual(r["message"], "Only 3 available")

    def test_out_of_stock_and_hidden_products(self):
        sold_out = product("Onion", stock="0")
        r = self.client.post(self.url, {"product": sold_out.pk, "action": "add"}, **AJAX).json()
        self.assertEqual(r["qty"], 0)
        hidden = product("Secret", is_active=False)
        self.assertEqual(self.client.post(self.url, {"product": hidden.pk}).status_code, 404)

    def test_without_javascript_redirects(self):
        r = self.client.post(self.url, {"product": self.tomato.pk, "action": "add", "next": "/products/"})
        self.assertRedirects(r, "/products/", fetch_redirect_response=False)
        r = self.client.post(self.url, {"product": self.tomato.pk, "action": "add", "next": "https://evil.test/"})
        self.assertRedirects(r, reverse("orders:cart"))

    def test_cart_page_and_badge(self):
        self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        r = self.client.get(reverse("orders:cart"))
        self.assertContains(r, "Tomato")
        self.assertContains(r, "Minimum order is ₹100")
        self.assertEqual(r.context["cart_count"], 1)

    def test_cart_page_updates_without_reload(self):
        self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        r = self.client.get(reverse("orders:cart"))
        self.assertContains(r, 'name="page" value="cart"')
        self.assertNotContains(r, "data-reload")
        j = self.client.post(self.url, {"product": self.tomato.pk, "action": "inc", "page": "cart"}, **AJAX).json()
        self.assertIn("₹100", j["page_html"])           # line total and bill refreshed
        self.assertIn("₹130", j["bar_html"])             # to pay incl. ₹30 delivery
        j = self.client.post(self.url, {"product": self.tomato.pk, "action": "remove", "page": "cart"}, **AJAX).json()
        self.assertIn("Your cart is empty", j["page_html"])
        self.assertNotIn("Checkout progress", j["page_html"])  # no 1-2-3 steps when there is nothing to buy
        self.assertIn(f'data-cart-control="{self.tomato.pk}"', j["page_html"])  # something to add instead
        self.assertEqual(j["bar_html"].strip(), "")       # checkout bar goes away
        # Other pages get only the small button, not the whole cart
        j = self.client.post(self.url, {"product": self.tomato.pk, "action": "add"}, **AJAX).json()
        self.assertNotIn("page_html", j)

    def test_remove_one_item_and_undo(self):
        for _ in range(3):
            self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        r = self.client.get(reverse("orders:cart"))
        self.assertContains(r, "Remove Tomato from cart")
        j = self.client.post(self.url, {"product": self.tomato.pk, "action": "remove", "page": "cart"}, **AJAX).json()
        self.assertEqual(j["count"], 0)
        self.assertEqual(j["undo"]["quantity"], 3)
        self.assertEqual(j["undo"]["text"], "Removed Tomato")
        j = self.client.post(self.url, {"product": self.tomato.pk, "action": "set", "quantity": 3, "page": "cart"}, **AJAX).json()
        self.assertEqual(j["count"], 3)              # back with the same quantity
        self.assertIn("Tomato", j["page_html"])
        self.assertIsNone(j["undo"])

    def test_remove_without_javascript(self):
        self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        r = self.client.post(self.url, {"product": self.tomato.pk, "action": "remove", "next": "/cart/"}, follow=True)
        self.assertContains(r, "Removed Tomato")
        self.assertContains(r, "Your cart is empty")

    def test_clear_cart(self):
        self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        self.assertContains(self.client.get(reverse("orders:cart")), "Clear your cart?")
        self.assertEqual(self.client.get(reverse("orders:cart_clear")).status_code, 405)  # only by pressing the button
        r = self.client.post(reverse("orders:cart_clear"), follow=True)
        self.assertContains(r, "Your cart is cleared.")
        self.assertContains(r, "Your cart is empty")

    def test_cart_drops_products_that_were_hidden(self):
        self.client.post(self.url, {"product": self.tomato.pk, "action": "add"})
        Product.objects.filter(pk=self.tomato.pk).update(is_active=False)
        r = self.client.get(reverse("orders:cart"))
        self.assertContains(r, "Your cart is empty")


@mock.patch("django.utils.timezone.now", return_value=NOW)
class CheckoutTests(TestCase):
    def setUp(self):
        self.user = make_customer()
        self.client.force_login(self.user)
        self.tomato = product(price="50", stock="10")
        self.dal = product("Toor Dal", price="165", stock="5")
        self.addr = Address.objects.create(user=self.user, full_name="Ravi", phone="9876543210", house="12",
                                           street="Main Rd", city="Chennai", pincode="600001")

    def add(self, p, n=1):
        for _ in range(n):
            self.client.post(reverse("orders:cart_update"), {"product": p.pk, "action": "add"})

    def post(self, **kw):
        data = {"fulfilment": "delivery", "address": self.addr.pk, "date": "2026-12-15", "time": "12:30",
                "payment": "cod", "notes": "Ring twice"}
        data.update(kw)
        return self.client.post(reverse("orders:checkout"), data)

    # ---------- one delivery at a time (20-minute gap) ----------
    def book(self, hhmm, fulfilment="delivery", status=Order.Status.PLACED):
        h, m = map(int, hhmm.split(":"))
        return Order.objects.create(user=self.user, fulfilment=fulfilment, status=status,
                                    scheduled_for=timezone.make_aware(dt.datetime(2026, 12, 15, h, m)),
                                    customer_name="A", customer_phone="9000000001",
                                    subtotal=Decimal("100"), delivery_fee=Decimal("0"), total=Decimal("100"))

    def test_delivery_too_close_to_another_is_refused_with_next_free_time(self, _now):
        self.book("12:00")
        self.add(self.tomato, 2)
        r = self.post(time="12:10")
        self.assertEqual(Order.objects.count(), 1)
        self.assertContains(r, "busy with another order")
        self.assertContains(r, "The next free time is 12:20 PM.")
        self.assertEqual(self.post(time="11:45").status_code, 200)  # 15 min before is also too close
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(self.post(time="12:20").status_code, 302)  # exactly 20 min later is fine
        self.assertEqual(Order.objects.count(), 2)

    def test_gap_ignores_pickup_and_cancelled_orders(self, _now):
        self.book("12:00", status=Order.Status.CANCELLED)
        self.book("12:30", fulfilment="pickup")
        self.add(self.tomato, 2)
        self.assertEqual(self.post(time="12:05").status_code, 302)   # cancelled slot is free again
        self.add(self.tomato, 2)
        self.assertEqual(self.post(time="12:30", fulfilment="pickup", payment="at_store").status_code, 302)

    def test_slot_board_skips_booked_times(self, _now):
        store = StoreSettings.get()
        self.book("11:20")
        board = store.slot_board(dt.date(2026, 12, 15), "delivery")
        morning = dict(board["parts"])["Morning"]
        free = [s["value"] for s in morning if not s["booked"]]
        self.assertEqual(free, ["11:00", "11:40"])  # 11:20 is taken; 11:00 is exactly 20 min before, so allowed
        self.assertTrue(morning[0]["earliest"])
        self.assertIn({"value": "11:20", "label": "11:20 AM", "booked": True, "earliest": False}, morning)
        # pickup isn't limited by deliveries
        pickup = [s["value"] for s in dict(store.slot_board(dt.date(2026, 12, 15), "pickup")["parts"])["Morning"]]
        self.assertEqual(pickup[:3], ["11:00", "11:20", "11:40"])

    def test_other_exact_time_box(self, _now):
        self.add(self.tomato, 2)
        r = self.post(time="", time_mode="custom", time_custom="13:35")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(timezone.localtime(Order.objects.get().scheduled_for).strftime("%H:%M"), "13:35")

    def test_checkout_page_shows_slots(self, _now):
        self.book("11:20")
        self.add(self.tomato, 2)
        r = self.client.get(reverse("orders:checkout"))
        self.assertContains(r, 'value="11:40"')
        self.assertContains(r, "Earliest")
        self.assertContains(r, "Another delivery is booked at this time")

    def test_checkout_requires_login(self, _now):
        self.client.logout()
        r = self.client.get(reverse("orders:checkout"))
        self.assertIn(reverse("accounts:login"), r.url)

    def test_place_delivery_order(self, _now):
        self.add(self.tomato, 2)  # 100
        self.assertEqual(self.client.get(reverse("orders:checkout")).status_code, 200)
        r = self.post()
        order = Order.objects.get()
        self.assertRedirects(r, order.get_absolute_url() + "?placed=1")
        self.assertEqual(order.subtotal, Decimal("100"))
        self.assertEqual(order.delivery_fee, Decimal("30"))
        self.assertEqual(order.total, Decimal("130"))
        self.assertEqual(order.payment_method, Order.Payment.COD)
        self.assertEqual(order.pincode, "600001")
        self.assertTrue(order.number.startswith("CM261215"))
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.stock, Decimal("8"))
        self.assertEqual(self.client.session.get("cart"), {})
        self.assertContains(self.client.get(order.get_absolute_url() + "?placed=1"), "Order placed!")

    def test_free_delivery_and_pickup(self, _now):
        self.add(self.dal, 2)  # 330 -> free delivery
        self.post()
        self.assertEqual(Order.objects.get().delivery_fee, Decimal("0"))
        self.add(self.tomato, 2)
        self.post(fulfilment="pickup", address="")
        o = Order.objects.order_by("-pk").first()
        self.assertEqual((o.fulfilment, o.delivery_fee, o.payment_method, o.address),
                         ("pickup", Decimal("0"), Order.Payment.AT_STORE, ""))

    def test_minimum_order(self, _now):
        self.add(self.tomato)  # 50 < 100
        self.post()
        self.assertFalse(Order.objects.exists())

    def test_time_rules(self, _now):
        self.add(self.tomato, 2)
        self.assertIn("time", self.post(time="10:30").context["form"].errors)   # before 10:00 + 60 min
        self.assertIn("time", self.post(time="22:00").context["form"].errors)   # after closing
        self.assertIn("time", self.post(date="2026-12-25").context["form"].errors)  # too far ahead
        self.post(date="2026-12-16", time="08:15")
        self.assertEqual(timezone.localtime(Order.objects.get().scheduled_for).strftime("%d %H:%M"), "16 08:15")

    def test_pincode_and_address_ownership(self, _now):
        s = StoreSettings.get()
        s.serviceable_pincodes = "600099"
        s.save()
        self.add(self.tomato, 2)
        self.assertIn("address", self.post().context["form"].errors)
        other = make_customer("9000000009", "o@example.test")
        theirs = Address.objects.create(user=other, full_name="O", phone="9000000009", house="1", street="s",
                                        city="c", pincode="600099")
        self.assertIn("address", self.post(address=theirs.pk).context["form"].errors)
        self.assertFalse(Order.objects.exists())

    def test_stock_ran_out_before_placing(self, _now):
        self.add(self.tomato, 3)
        Product.objects.filter(pk=self.tomato.pk).update(stock=Decimal("1"))
        r = self.post()
        self.assertRedirects(r, reverse("orders:cart"), fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())

    def test_paused_orders(self, _now):
        s = StoreSettings.get()
        s.accepting_orders = False
        s.save()
        self.add(self.tomato, 2)
        self.assertRedirects(self.client.get(reverse("orders:checkout")), reverse("orders:cart"))


@mock.patch("django.utils.timezone.now", return_value=NOW)
class OrderTests(TestCase):
    def setUp(self):
        # the class-level patch only covers test methods, so freeze the clock here too
        clock = mock.patch("django.utils.timezone.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.user = make_customer()
        self.client.force_login(self.user)
        self.tomato = product(stock="10")
        for _ in range(2):
            self.client.post(reverse("orders:cart_update"), {"product": self.tomato.pk, "action": "add"})
        self.client.post(reverse("orders:checkout"), {"fulfilment": "pickup", "date": "2026-12-15",
                                                      "time": "12:00", "payment": "cod"})
        self.order = Order.objects.get()

    def test_list_detail_and_steps(self, _now):
        self.assertContains(self.client.get(reverse("orders:list")), self.order.number)
        r = self.client.get(self.order.get_absolute_url())
        self.assertContains(r, "Ready for pickup")
        first = self.order.steps()[0]
        self.assertEqual((first["label"], first["state"]), ("Order placed", "current"))
        self.assertIsNotNone(first["at"])
        self.assertIsNone(self.order.steps()[1]["at"])

    def test_cancel_restores_stock(self, _now):
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.stock, Decimal("8"))
        self.client.post(reverse("orders:cancel", args=[self.order.number]))
        self.order.refresh_from_db()
        self.tomato.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.CANCELLED)
        self.assertEqual(self.tomato.stock, Decimal("10"))
        self.assertFalse(self.order.cancel())  # second cancel does nothing
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.stock, Decimal("10"))

    def test_cannot_cancel_once_packed(self, _now):
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.PACKED)
        self.client.post(reverse("orders:cancel", args=[self.order.number]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PACKED)

    def test_other_customers_cannot_see_order(self, _now):
        self.client.force_login(make_customer("9000000009", "o@example.test"))
        self.assertEqual(self.client.get(self.order.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.post(reverse("orders:cancel", args=[self.order.number])).status_code, 404)

    def test_reorder(self, _now):
        self.client.post(reverse("orders:reorder", args=[self.order.number]))
        self.assertEqual(self.client.session["cart"], {str(self.tomato.pk): 2})


class StoreAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.test", "x-Test-pass-123")
        self.client.force_login(self.admin)

    def test_admin_pages(self):
        for name in ["admin:orders_order_changelist", "admin:accounts_profile_changelist", "admin:index"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        r = self.client.get(reverse("admin:orders_storesettings_changelist"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(r.url).status_code, 200)

    @mock.patch("django.utils.timezone.now", return_value=NOW)
    def test_admin_cancel_action_restores_stock(self, _now):
        user = make_customer()
        p = product(stock="5")
        o = Order.objects.create(user=user, fulfilment="pickup", scheduled_for=NOW, customer_name="R",
                                 customer_phone="9876543210", payment_method="at_store",
                                 subtotal=Decimal("100"), total=Decimal("100"))
        o.items.create(product=p, name=p.name, unit_label="1 kg", price=Decimal("50"), quantity=2)
        Product.objects.filter(pk=p.pk).update(stock=Decimal("3"))
        self.client.post(reverse("admin:orders_order_changelist"), {"action": "cancel_orders", "_selected_action": [o.pk]})
        p.refresh_from_db()
        self.assertEqual(p.stock, Decimal("5"))
        self.client.post(reverse("admin:orders_order_changelist"), {"action": "mark_confirmed", "_selected_action": [o.pk]})
        o.refresh_from_db()
        self.assertEqual(o.status, Order.Status.CANCELLED)  # cancelled orders aren't moved on


@mock.patch("django.utils.timezone.now", return_value=NOW)
class ScheduleAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.test", "x-Test-pass-123")
        self.client.force_login(self.admin)
        self.url = reverse("admin:orders_order_schedule")

    def order(self, day, hhmm, fulfilment="delivery", status=Order.Status.PLACED, name="Asha"):
        h, m = map(int, hhmm.split(":"))
        return Order.objects.create(
            user=self.admin, fulfilment=fulfilment, status=status, customer_name=name, customer_phone="9000000001",
            scheduled_for=timezone.make_aware(dt.datetime(2026, 12, day, h, m)),
            subtotal=Decimal("100"), delivery_fee=Decimal("0"), total=Decimal("100"))

    def test_orders_listed_by_time_and_grouped(self, _now):
        self.order(15, "18:30", name="Evening Esha")
        self.order(15, "09:40", name="Early Arun")       # before NOW (10:00) and still open -> late
        self.order(15, "13:00", fulfilment="pickup", name="Pickup Priya")
        self.order(16, "11:00", name="Tomorrow Tara")
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertLess(html.index("Early Arun"), html.index("Pickup Priya"))
        self.assertLess(html.index("Pickup Priya"), html.index("Evening Esha"))
        self.assertNotIn("Tomorrow Tara", html)
        self.assertEqual([p["name"] for p in r.context["parts"]], ["Morning", "Afternoon", "Evening"])
        self.assertTrue(r.context["parts"][0]["rows"][0]["late"])
        self.assertContains(r, "until 10:00 AM")  # 20-minute delivery block

    def test_filters_and_other_days(self, _now):
        self.order(15, "12:00", name="Delivery Dev")
        self.order(15, "12:30", fulfilment="pickup", name="Pickup Priya")
        self.order(15, "14:00", status=Order.Status.CANCELLED, name="Cancelled Chitra")
        self.order(16, "11:00", name="Tomorrow Tara")
        r = self.client.get(self.url, {"type": "pickup"})
        self.assertContains(r, "Pickup Priya")
        self.assertNotContains(r, "Delivery Dev")
        self.assertNotContains(self.client.get(self.url), "Cancelled Chitra")
        self.assertContains(self.client.get(self.url, {"cancelled": "1"}), "Cancelled Chitra")
        self.assertContains(self.client.get(self.url, {"day": "2026-12-16"}), "Tomorrow Tara")
        self.assertEqual(self.client.get(self.url, {"day": "nonsense"}).status_code, 200)
        today = next(d for d in self.client.get(self.url).context["days"] if d["label"] == "Today")
        self.assertEqual(today["count"], 2)  # cancelled not counted

    def test_staff_without_order_access_is_refused(self, _now):
        staff = User.objects.create_user("helper", password="x-Test-pass-123", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)


@mock.patch("django.utils.timezone.now", return_value=NOW)
class LiveOrderAlertTests(TestCase):
    """The admin's new-order alerts (OrderAdmin.live_view + static/js/admin-orders.js)."""

    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.test", "x-Test-pass-123")
        self.url = reverse("admin:orders_order_live")

    def order(self, name="Asha", total="250", fulfilment="delivery", hour=12):
        return Order.objects.create(
            user=self.admin, fulfilment=fulfilment, customer_name=name, customer_phone="9000000001",
            scheduled_for=timezone.make_aware(dt.datetime(2026, 12, 15, hour, 20)),
            subtotal=Decimal(total), delivery_fee=Decimal("0"), total=Decimal(total))

    def ev(self, order, status=Order.Status.PLACED):
        return order.events.filter(status=status).latest("pk").pk

    def test_first_call_sends_recent_list_but_nothing_fresh(self, _now):
        self.client.force_login(self.admin)
        a, b = self.order(name="Asha"), self.order(name="Bala")
        data = self.client.get(self.url).json()
        self.assertEqual(data["latest"], self.ev(b))
        self.assertEqual(data["fresh"], [])
        self.assertEqual([n["customer"] for n in data["recent"]], ["Bala", "Asha"])  # newest first
        self.assertEqual(data["waiting"], 2)

    def test_new_orders_and_cancellations_after_seen_id(self, _now):
        self.client.force_login(self.admin)
        seen = self.ev(self.order(name="Old"))
        a = self.order(name="Asha", total="320.50", hour=14)
        b = self.order(name="Bala", fulfilment="pickup", hour=9)
        b.status = Order.Status.CONFIRMED
        b.save()  # status steps other than placed / cancelled are not notifications
        a.cancel()
        r = self.client.get(self.url, {"after": seen})
        self.assertIn("no-cache", r["Cache-Control"])
        fresh = r.json()["fresh"]
        self.assertEqual([(n["customer"], n["kind"]) for n in fresh],
                         [("Asha", "new"), ("Bala", "new"), ("Asha", "cancelled")])  # oldest first
        self.assertEqual(fresh[0]["total"], "₹320.50")
        self.assertEqual(fresh[0]["type"], "Delivery")
        self.assertEqual(fresh[0]["when"], "today, 2:20 PM")
        self.assertEqual(fresh[0]["url"], reverse("admin:orders_order_change", args=[a.pk]))
        self.assertIsNotNone(dt.datetime.fromisoformat(fresh[0]["at"]).tzinfo)  # a full date and time
        self.assertEqual(fresh[1]["type"], "Pickup")
        self.assertEqual(fresh[1]["total"], "₹250")
        self.assertEqual(self.client.get(self.url, {"after": fresh[-1]["id"]}).json()["fresh"], [])

    def test_recent_list_is_capped(self, _now):
        self.client.force_login(self.admin)
        for i in range(17):
            self.order(name=f"C{i}")
        self.assertEqual(len(self.client.get(self.url).json()["recent"]), 15)

    def test_bell_in_top_bar(self, _now):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("admin:index"))
        self.assertContains(r, "data-mf-notify")
        self.assertContains(r, "Mark all as read")

    def test_signed_out_and_staff_without_access_get_nothing(self, _now):
        self.order(name="Secret Sita")
        r = self.client.get(self.url, {"after": 0})
        self.assertEqual(r.status_code, 302)  # to the admin sign-in page
        self.assertNotContains(r, "Secret Sita", status_code=302)
        self.client.force_login(User.objects.create_user("helper", password="x-Test-pass-123", is_staff=True))
        r = self.client.get(self.url, {"after": 0})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("Secret Sita", r.content.decode())
        self.assertNotContains(self.client.get(reverse("admin:index")), "data-mf-notify")  # no bell either

    def test_script_loaded_on_admin_pages(self, _now):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("admin:index"))
        self.assertContains(r, "js/admin-orders.js?feed=" + self.url)


class ConfirmSheetTests(TestCase):
    """No browser confirm() pop-ups: forms use the shop's own sheet (data-confirm)."""

    def test_cancel_and_remove_use_the_shop_sheet(self):
        import pathlib
        from django.conf import settings
        for path in pathlib.Path(settings.BASE_DIR, "templates").rglob("*.html"):
            self.assertNotIn("confirm(", path.read_text(encoding="utf-8"), path)
        self.assertNotIn("confirm(", pathlib.Path(settings.BASE_DIR, "static/js/store.js").read_text(encoding="utf-8"))

    def test_order_page_has_sheet_and_cancel_form(self):
        user = make_customer()
        self.client.force_login(user)
        order = Order.objects.create(user=user, fulfilment="pickup", scheduled_for=NOW, customer_name="R",
                                     customer_phone="9876543210", subtotal=Decimal("100"), total=Decimal("100"))
        r = self.client.get(order.get_absolute_url())
        self.assertContains(r, 'id="confirm-dialog"')
        self.assertContains(r, 'data-confirm="Cancel this order?"')
        self.assertContains(r, "Cancelling…")


class DeliveryDayTests(TestCase):
    """Customers choose only today or tomorrow (StoreSettings.max_days_ahead = 1)."""

    def test_today_and_tomorrow_only(self):
        store = StoreSettings.get()
        self.assertEqual(store.max_days_ahead, 1)
        self.assertEqual(store.available_dates(NOW), [dt.date(2026, 12, 15), dt.date(2026, 12, 16)])
        day_after = timezone.make_aware(dt.datetime(2026, 12, 17, 11, 0))
        self.assertEqual(store.validate_slot(day_after, now=NOW), "You can choose today or tomorrow only.")
        self.assertFalse(store.validate_slot(timezone.make_aware(dt.datetime(2026, 12, 16, 11, 0)), now=NOW))  # no problem

    def test_late_at_night_only_tomorrow(self):
        store = StoreSettings.get()
        late = timezone.make_aware(dt.datetime(2026, 12, 15, 22, 30))  # after closing
        self.assertEqual(store.available_dates(late), [dt.date(2026, 12, 16)])


class BillTests(TestCase):
    """Bill and bag-label PDFs, GST split and bill numbers."""
    GSTIN = "27AAPFU0939F1ZV"  # published sample number

    def setUp(self):
        self.user = make_customer()
        self.admin = User.objects.create_superuser("owner", "owner@example.test", "x-Test-pass-123")
        self.rice = product("Rice", "105", gst_rate=Decimal("5"), hsn_code="1006")
        self.tomato = product("Tomato", "50", hsn_code="0702", name_ta="தக்காளி")

    def gst_on(self, **kw):
        store = StoreSettings.get()
        store.gstin, store.bill_address = self.GSTIN, "12, Main Road"
        for k, v in kw.items():
            setattr(store, k, v)
        store.full_clean()
        store.save()

    def order(self, *products, fee="30", status=Order.Status.PLACED, **kw):
        products = products or (self.rice, self.tomato)
        subtotal = sum(p.price for p in products)
        o = Order.objects.create(user=self.user, **{**dict(
            fulfilment="delivery", customer_name="Ravi", customer_phone="9876543210", address="Ravi, 1 Main Road",
            payment_method="cod", scheduled_for=NOW, subtotal=subtotal, delivery_fee=Decimal(fee),
            total=subtotal + Decimal(fee)), **kw})
        for p in products:
            OrderItem.objects.create(order=o, product=p, name=p.name, unit_label=p.unit_label, price=p.price,
                                     quantity=1, gst_rate=p.gst_rate, hsn_code=p.hsn_code)
        if status != o.status:
            o.status = status
            o.save()
        return o

    def assertPdf(self, r, name):
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn(f'attachment; filename="{name}', r["Content-Disposition"])
        self.assertIn("no-store", r["Cache-Control"])
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_gst_number_check(self):
        validate_gstin(self.GSTIN)
        validate_gstin(self.GSTIN.lower())
        for bad in ["27AAPFU0939F1ZX", "27AAPFU0939F1Z", "99AAPFU0939F1ZV", "hello"]:
            with self.assertRaises(ValidationError):
                validate_gstin(bad)
        with self.assertRaises(ValidationError):
            self.gst_on(bill_address="")

    def test_tax_split_always_adds_up(self):
        self.assertEqual(split_tax(Decimal("105"), Decimal("5")), (Decimal("100.00"), Decimal("2.50"), Decimal("2.50")))
        for paise in range(1, 2000, 7):
            for rate in ("0", "0.25", "5", "12", "18", "40"):
                amount = Decimal(paise) / 100
                taxable, cgst, sgst = split_tax(amount, Decimal(rate))
                self.assertEqual(taxable + cgst + sgst, amount)
                self.assertEqual(cgst, sgst)

    def test_numbers_run_in_order_of_confirming_and_only_once(self):
        self.gst_on()
        a, b = self.order(), self.order()
        self.assertEqual(Bill.objects.count(), 0)  # nothing is numbered before the shop confirms
        for o in (b, a):
            o.status = Order.Status.CONFIRMED
            o.save()
        b.status = Order.Status.PACKED
        b.save()
        self.assertEqual([b.bill.serial, a.bill.serial], [1, 2])
        self.assertEqual(Bill.objects.count(), 2)

    def test_numbers_restart_each_financial_year(self):
        self.gst_on()
        for day, number in [((2027, 3, 31), "MF/26-27/0001"), ((2027, 4, 1), "MF/27-28/0001"), ((2027, 4, 2), "MF/27-28/0002")]:
            with mock.patch("django.utils.timezone.now", return_value=timezone.make_aware(dt.datetime(*day, 12))):
                self.assertEqual(self.order(status=Order.Status.CONFIRMED).bill.number, number)

    def test_old_bills_keep_their_details(self):
        self.gst_on()
        o = self.order(status=Order.Status.CONFIRMED)
        self.gst_on(bill_address="New address", delivery_gst_rate=Decimal("18"))
        self.rice.gst_rate = Decimal("18")
        self.rice.save()
        d = bill_data(Order.objects.get(pk=o.pk))
        self.assertEqual(d["bill"].seller_address, "12, Main Road")
        self.assertEqual([r["rate"] for r in d["rows"]], [5, 0, 0])

    def test_document_name_and_totals(self):
        self.gst_on()
        C = Order.Status.CONFIRMED
        mixed = bill_data(self.order(status=C))
        self.assertEqual(mixed["title"], "Invoice-cum-Bill of Supply")
        self.assertEqual((mixed["taxable"], mixed["cgst"], mixed["total"]), (Decimal("180.00"), Decimal("2.50"), Decimal("185")))
        self.assertEqual(bill_data(self.order(self.rice, status=C))["title"], "Tax Invoice")
        self.assertEqual(bill_data(self.order(self.tomato, status=C))["title"], "Bill of Supply")

    def test_without_gst_number_it_is_a_simple_bill(self):
        d = bill_data(self.order(status=Order.Status.CONFIRMED))
        self.assertEqual((d["bill"], d["title"]), (None, "Bill"))
        self.assertEqual(Bill.objects.count(), 0)

    def test_customer_download(self):
        o = self.order()
        url = reverse("orders:bill", args=[o.number])
        self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(o.get_absolute_url()), url)
        self.assertRedirects(self.client.get(url), o.get_absolute_url())  # not confirmed yet
        o.status = Order.Status.CONFIRMED
        o.save()
        self.assertContains(self.client.get(o.get_absolute_url()), url)
        self.assertPdf(self.client.get(url), f"bill-{o.number}")
        self.client.cookies["lang"] = "ta"
        self.assertPdf(self.client.get(url), f"bill-{o.number}")
        self.client.force_login(make_customer(phone="9876500000", email="other@example.test"))
        self.assertEqual(self.client.get(url).status_code, 404)  # someone else's bill

    def test_admin_downloads(self):
        self.gst_on()
        o, waiting = self.order(status=Order.Status.CONFIRMED), self.order()
        bill, label = (reverse(f"admin:orders_order_{x}", args=[o.pk]) for x in ("bill", "label"))
        self.assertEqual(self.client.get(bill).status_code, 302)  # signed out
        self.client.force_login(User.objects.create_user("helper", password="x-Test-pass-123", is_staff=True))
        self.assertEqual(self.client.get(bill).status_code, 403)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin:orders_order_change", args=[o.pk]))
        self.assertContains(page, bill)
        self.assertContains(page, label)
        self.assertContains(page, o.bill.number)
        self.assertPdf(self.client.get(bill), f"bill-{o.number}")
        self.assertPdf(self.client.get(label), f"label-{o.number}")
        self.assertEqual(self.client.get(reverse("admin:orders_order_label", args=[waiting.pk])).status_code, 302)
        for act, name in [("download_bills", "bills-"), ("download_labels", "labels-")]:
            r = self.client.post(reverse("admin:orders_order_changelist"),
                                 {"action": act, "_selected_action": [o.pk, waiting.pk]})
            self.assertPdf(r, name)
        o.cancel()
        self.assertPdf(self.client.get(bill), f"bill-{o.number}")  # kept, marked CANCELLED
        self.assertEqual(self.client.get(label).status_code, 302)

    def test_many_labels_and_long_bill(self):
        items = [product(f"Item {i}", "10", gst_rate=Decimal("5")) for i in range(40)]
        big = self.order(*items, status=Order.Status.CONFIRMED)
        self.assertTrue(bill_pdf([big]).startswith(b"%PDF"))
        self.assertTrue(label_pdf([big] * 9).startswith(b"%PDF"))

    def test_checkout_copies_tax_to_the_order(self):
        from orders.cart import Cart
        from orders.views import _place_order
        request = mock.Mock(session=self.client.session, user=self.user)
        cart = Cart(request)
        cart.add(self.rice, 2)
        order, problems = _place_order(request, cart, {
            "fulfilment": "pickup", "payment": "at_store",
            "scheduled_for": (timezone.localtime() + dt.timedelta(days=1)).replace(hour=12, minute=0)}, StoreSettings.get())
        self.assertEqual(problems, [])
        item = order.items.get()
        self.assertEqual((item.gst_rate, item.hsn_code), (5, "1006"))


@mock.patch("django.utils.timezone.now", return_value=NOW)
class CustomerNotificationTests(TestCase):
    def setUp(self):
        clock = mock.patch("django.utils.timezone.now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.user = make_customer()
        self.client.force_login(self.user)
        tomato = product(stock="10")
        for _ in range(2):  # enough for the minimum order
            self.client.post(reverse("orders:cart_update"), {"product": tomato.pk, "action": "add"})
        self.client.post(reverse("orders:checkout"), {"fulfilment": "pickup", "date": "2026-12-15",
                                                      "time": "12:00", "payment": "cod"})
        self.order = Order.objects.get()

    def feed(self):
        return self.client.get(reverse("orders:notifications")).json()["items"]

    def set_status(self, status):
        self.order.status = status
        self.order.save()

    def test_bell_in_header_for_customers_only(self, _now):
        self.assertContains(self.client.get(reverse("catalog:home")), "data-notify")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("catalog:home")), "data-notify")
        staff = User.objects.create_user("boss", password="x", is_staff=True)
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(reverse("catalog:home")), "data-notify")

    def test_placing_the_order_is_not_a_notification(self, _now):
        self.assertEqual(self.feed(), [])

    def test_each_shop_step_is_a_notification_newest_first(self, _now):
        for s in ("confirmed", "packed", "ready_for_pickup", "collected"):
            self.set_status(s)
        items = self.feed()
        self.assertEqual([i["icon"] for i in items], ["bag", "store", "package", "thumb"])
        self.assertEqual(items[-1]["text"], "The shop has confirmed your order.")
        self.assertIn(self.order.number, items[0]["title"])
        self.assertEqual(items[0]["url"], self.order.get_absolute_url())
        self.assertTrue(items[0]["id"] > items[1]["id"])

    def test_own_cancel_is_quiet_but_shop_cancel_is_told(self, _now):
        self.client.post(reverse("orders:cancel", args=[self.order.number]))
        self.assertEqual(self.feed(), [])
        self.order.refresh_from_db()
        self.order.status = "placed"; self.order.save()  # back to placed (by staff), then the shop cancels it
        self.order.cancel()
        items = self.feed()
        self.assertTrue(items[0]["cancelled"])
        self.assertIn("cancelled", items[0]["text"])

    def test_only_your_own_orders(self, _now):
        self.set_status("confirmed")
        other = make_customer(phone="9123456780", email="other@example.test", name="Other Person")
        self.client.force_login(other)
        self.assertEqual(self.feed(), [])

    def test_needs_sign_in(self, _now):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("orders:notifications")).status_code, 302)

    def test_tamil_text(self, _now):
        self.set_status("out_for_delivery")
        from django.utils import translation
        with translation.override("ta"):
            from .models import OrderEvent
            self.assertEqual(str(OrderEvent.objects.filter(status="out_for_delivery").get().notice),
                             "உங்கள் ஆர்டர் உங்களை நோக்கி வந்துகொண்டிருக்கிறது.")


PUSH_KEYS = {"VAPID_PUBLIC_KEY": "BPublicKeyForTests", "VAPID_PRIVATE_KEY": "private-key-for-tests",
             "VAPID_SUBJECT": "https://shop.example"}
DEVICE = {"endpoint": "https://push.example.com/send/abc123", "keys": {"p256dh": "BKeyP256", "auth": "authsecret"}}


@override_settings(**PUSH_KEYS)
@mock.patch("django.utils.timezone.now", return_value=NOW)
class PushAlertTests(TestCase):
    """Order alerts on the customer's phone when the store isn't open (orders/push.py)."""

    def setUp(self):
        CustomerNotificationTests.setUp(self)
        # Send right away instead of in a background thread
        run_now = mock.patch("orders.push._run_later", side_effect=lambda fn, *args: fn(*args))
        run_now.start()
        self.addCleanup(run_now.stop)
        self.run_now = run_now
        webpush = mock.patch("pywebpush.webpush")
        self.webpush = webpush.start()
        self.addCleanup(webpush.stop)

    def subscribe(self, device=DEVICE, **extra):
        return self.client.post(reverse("orders:push_subscribe"), json.dumps(device),
                                content_type="application/json", **extra)

    def move_order(self, status):
        with self.captureOnCommitCallbacks(execute=True):
            self.order.status = status
            self.order.save()

    def sent(self):
        return [json.loads(c.kwargs["data"]) for c in self.webpush.call_args_list]

    def test_turning_alerts_on_saves_this_device(self, _now):
        self.assertEqual(self.subscribe().json(), {"ok": True})
        sub = PushSubscription.objects.get()
        self.assertEqual((sub.user, sub.endpoint, sub.p256dh, sub.auth, sub.language),
                         (self.user, DEVICE["endpoint"], "BKeyP256", "authsecret", "en"))
        self.assertEqual(self.client.session["push_endpoint"], DEVICE["endpoint"])
        self.subscribe()  # again: still one device
        self.assertEqual(PushSubscription.objects.count(), 1)

    def test_device_follows_whoever_signed_in_last(self, _now):
        self.subscribe()
        other = User.objects.create_user("9000000001", password="x")
        self.client.force_login(other)
        self.assertEqual(self.subscribe().status_code, 200)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.user, other)

    def test_bad_requests_are_refused(self, _now):
        for bad in ({}, {"endpoint": "http://not-secure.example", "keys": DEVICE["keys"]},
                    {"endpoint": DEVICE["endpoint"], "keys": {}}, ["nope"]):
            self.assertEqual(self.subscribe(bad).status_code, 400)
        self.assertEqual(self.client.post(reverse("orders:push_subscribe"), "not json",
                                          content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(reverse("orders:push_subscribe")).status_code, 405)
        self.client.logout()
        self.assertEqual(self.subscribe().status_code, 302)
        self.assertFalse(PushSubscription.objects.exists())

    def test_turning_alerts_off(self, _now):
        self.subscribe()
        self.client.post(reverse("orders:push_unsubscribe"), json.dumps({"endpoint": DEVICE["endpoint"]}),
                         content_type="application/json")
        self.assertFalse(PushSubscription.objects.exists())

    def test_signing_out_stops_alerts_on_this_device_only(self, _now):
        self.subscribe()
        PushSubscription.objects.create(user=self.user, endpoint="https://push.example.com/other-phone", p256dh="k", auth="a")
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(list(PushSubscription.objects.values_list("endpoint", flat=True)),
                         ["https://push.example.com/other-phone"])

    def test_shop_step_sends_an_alert(self, _now):
        self.subscribe()
        self.move_order("confirmed")
        [alert] = self.sent()
        self.assertEqual(alert["body"], "The shop has confirmed your order.")
        self.assertIn(self.order.number, alert["title"])
        self.assertEqual(alert["url"], self.order.get_absolute_url())
        kwargs = self.webpush.call_args.kwargs
        self.assertEqual(kwargs["subscription_info"], DEVICE)
        self.assertEqual(kwargs["vapid_private_key"], "private-key-for-tests")
        self.assertEqual(kwargs["vapid_claims"], {"sub": "https://shop.example"})

    def test_alert_is_in_the_customers_language(self, _now):
        self.client.cookies["lang"] = "ta"
        self.subscribe()
        self.move_order("out_for_delivery")
        self.assertEqual(self.sent()[0]["body"], "உங்கள் ஆர்டர் உங்களை நோக்கி வந்துகொண்டிருக்கிறது.")

    def test_own_cancel_sends_nothing(self, _now):
        self.subscribe()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("orders:cancel", args=[self.order.number]))
        self.assertEqual(self.sent(), [])

    def test_gone_devices_are_forgotten(self, _now):
        from pywebpush import WebPushException
        self.subscribe()
        self.webpush.side_effect = WebPushException("gone", response=mock.Mock(status_code=410))
        self.move_order("confirmed")
        self.assertFalse(PushSubscription.objects.exists())

    def test_other_failures_keep_the_device(self, _now):
        from pywebpush import WebPushException
        self.subscribe()
        self.webpush.side_effect = WebPushException("busy", response=mock.Mock(status_code=500))
        with self.assertLogs("orders.push", "WARNING"):
            self.move_order("confirmed")
        self.webpush.side_effect = OSError("network down")
        with self.assertLogs("orders.push", "WARNING"):
            self.move_order("packed")
        self.assertTrue(PushSubscription.objects.exists())

    @override_settings(VAPID_PRIVATE_KEY="")
    def test_no_keys_no_alerts_and_no_prompt(self, _now):
        PushSubscription.objects.create(user=self.user, endpoint=DEVICE["endpoint"], p256dh="k", auth="a")
        self.move_order("confirmed")
        self.assertEqual(self.sent(), [])
        self.assertNotContains(self.client.get(self.order.get_absolute_url()), "data-push-box")

    def test_prompt_on_open_orders(self, _now):
        page = self.client.get(self.order.get_absolute_url())
        self.assertContains(page, "data-push-quiet")
        self.assertContains(page, 'data-key="BPublicKeyForTests"')
        self.move_order("cancelled")
        self.assertNotContains(self.client.get(self.order.get_absolute_url()), "data-push-quiet")

    def test_vercel_sends_before_the_page_finishes(self, _now):
        from orders import push
        self.run_now.stop()  # use the real _run_later
        for on_vercel, threads in ((True, 0), (False, 1)):
            job = mock.Mock(side_effect=OSError("network down"))
            with self.settings(ON_VERCEL=on_vercel), mock.patch("orders.push.threading.Thread") as thread:
                if on_vercel:
                    with self.assertLogs("orders.push", "ERROR"):  # a failed alert never breaks the save
                        push._run_later(job, 1)
                else:
                    push._run_later(job, 1)
            self.assertEqual((job.call_count, thread.call_count), (1 - threads, threads))

    def test_background_script_and_manifest(self, _now):
        sw = self.client.get("/sw.js")
        self.assertEqual(sw["Content-Type"], "application/javascript")
        self.assertContains(sw, 'addEventListener("push"')
        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest["Content-Type"], "application/manifest+json")
        data = manifest.json()
        self.assertEqual((data["start_url"], data["display"]), ("/", "standalone"))
        self.assertEqual(len(data["icons"]), 3)
        self.assertContains(self.client.get(reverse("catalog:home")), 'rel="manifest"')

    def test_deleting_the_account_removes_its_devices(self, _now):
        self.subscribe()
        self.user.orders.all().delete()  # as "Delete my account" does
        self.user.delete()
        self.assertFalse(PushSubscription.objects.exists())
