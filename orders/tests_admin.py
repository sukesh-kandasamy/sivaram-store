"""The admin panel: one-tap order steps, stock, prices, sales report, and what helpers may see."""
import datetime as dt
import re
from decimal import Decimal
from html import unescape
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.tests import make_customer
from catalog.models import Category, Product

from .models import Order, OrderEvent, StoreSettings
from .tests import product

S = Order.Status
PASSWORD = "x-Test-pass-123"


class PanelCase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_superuser("owner", "owner@example.test", PASSWORD)
        self.helper = User.objects.create_user("helper", password=PASSWORD, is_staff=True)
        self.helper.groups.add(Group.objects.get(name="Helpers"))
        self.customer = make_customer()
        self.client.force_login(self.owner)

    def order(self, status=S.PLACED, fulfilment="delivery", total="100", name="Asha", items=(), **kw):
        o = Order.objects.create(user=self.customer, status=status, fulfilment=fulfilment, customer_name=name,
                                 customer_phone="9000000001", address=f"{name}, 1 Main Road, Coimbatore - 641022",
                                 scheduled_for=timezone.now() + dt.timedelta(hours=2), payment_method="cod",
                                 subtotal=Decimal(total), total=Decimal(total), **kw)
        for p, q in items:
            o.items.create(product=p, name=p.name, unit_label=p.unit_label, price=p.price, quantity=q)
        return o

    def step(self, order, to, **kw):
        ids = order if isinstance(order, str) else order.pk
        r = self.client.post(reverse("admin:orders_order_step"), {"ids": ids, "to": to, **kw})
        if not isinstance(order, str):
            order.refresh_from_db()
        return r

    def undo(self, token):
        return self.client.post(reverse("admin:orders_order_undo"), {"undo": token})


class OrderStepTests(PanelCase):
    def test_delivery_goes_through_every_step(self):
        o = self.order()
        for to in (S.CONFIRMED, S.PACKED, S.OUT_FOR_DELIVERY):
            self.assertTrue(self.step(o, to).json()["ok"])
            self.assertEqual(o.status, to)
        self.assertFalse(self.step(o, S.DELIVERED).json()["ok"])  # must say how it was paid
        self.assertEqual(o.status, S.OUT_FOR_DELIVERY)
        self.assertTrue(self.step(o, S.DELIVERED, paid_by="upi").json()["ok"])
        self.assertEqual((o.status, o.payment_status, o.paid_by), (S.DELIVERED, "paid", "upi"))
        self.assertIsNotNone(o.paid_at)

    def test_pickup_steps_and_already_paid(self):
        o = self.order(status=S.PACKED, fulfilment="pickup")
        self.assertEqual(self.step(o, S.OUT_FOR_DELIVERY).status_code, 409)  # not a step for pickups
        self.step(o, S.READY_FOR_PICKUP)
        self.assertTrue(self.step(o, "paid", paid_by="cash").json()["ok"])
        self.assertTrue(self.step(o, S.COLLECTED).json()["ok"])  # paid before: no question again
        self.assertEqual((o.status, o.paid_by), (S.COLLECTED, "cash"))

    def test_steps_cannot_be_skipped_or_done_twice(self):
        o = self.order()
        self.assertEqual(self.step(o, S.PACKED).status_code, 409)
        self.step(o, S.CONFIRMED)
        self.assertEqual(self.step(o, S.CONFIRMED).status_code, 409)
        self.assertEqual(OrderEvent.objects.filter(order=o, status=S.CONFIRMED).count(), 1)

    def test_undo_puts_everything_back(self):
        o = self.order(status=S.OUT_FOR_DELIVERY)
        token = self.step(o, S.DELIVERED, paid_by="cash").json()["undo"]
        self.assertTrue(self.undo(token).json()["ok"])
        o.refresh_from_db()
        self.assertEqual((o.status, o.payment_status, o.paid_by, o.paid_at), (S.OUT_FOR_DELIVERY, "pending", "", None))
        self.assertFalse(o.events.filter(status=S.DELIVERED).exists())
        self.assertFalse(self.undo(token).json()["ok"])  # only once

    def test_undo_confirm_is_not_announced_as_a_new_order(self):
        o = self.order()
        latest = self.client.get(reverse("admin:orders_order_live")).json()["latest"]
        self.undo(self.step(o, S.CONFIRMED).json()["undo"])
        self.assertEqual(self.client.get(reverse("admin:orders_order_live")).json()["latest"], latest)

    def test_undo_refused_after_another_change_or_when_old_or_made_up(self):
        o = self.order()
        token = self.step(o, S.CONFIRMED).json()["undo"]
        self.step(o, S.PACKED)
        self.assertEqual(self.undo(token).status_code, 409)
        self.assertEqual(self.undo("made-up").status_code, 400)
        fresh = self.step(o, S.OUT_FOR_DELIVERY).json()["undo"]
        with mock.patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 600):
            self.assertEqual(self.undo(fresh).status_code, 400)
        o.refresh_from_db()
        self.assertEqual(o.status, S.OUT_FOR_DELIVERY)

    def test_undo_keeps_the_gst_bill_number(self):
        store = StoreSettings.get()
        store.gstin, store.bill_address = "27AAPFU0939F1ZV", "12, Main Road"
        store.save()
        o = self.order()
        self.undo(self.step(o, S.CONFIRMED).json()["undo"])
        self.step(o, S.CONFIRMED)
        self.assertEqual(Order.objects.get(pk=o.pk).bill.serial, 1)

    def test_cancel_restores_stock_and_has_no_undo(self):
        p = product(stock="3")
        o = self.order(items=[(p, 2)])
        r = self.step(o, "cancelled").json()
        self.assertEqual((r["ok"], r["undo"], o.status), (True, "", S.CANCELLED))
        p.refresh_from_db()
        self.assertEqual(p.stock, 5)
        done = self.order(status=S.DELIVERED)
        self.assertEqual(self.step(done, "cancelled").status_code, 409)

    def test_several_at_once_with_one_undo(self):
        a, b, c = self.order(), self.order(), self.order(status=S.PACKED)
        r = self.step(f"{a.pk},{b.pk},{c.pk}", S.CONFIRMED).json()
        self.assertIn("2 orders", r["message"])
        self.assertIn("1 skipped", r["message"])
        self.undo(r["undo"])
        self.assertEqual(Order.objects.filter(status=S.PLACED).count(), 2)

    def test_only_posts_from_staff_who_may_change_orders(self):
        o, url = self.order(), reverse("admin:orders_order_step")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.customer)
        self.assertEqual(self.step(o, S.CONFIRMED).status_code, 302)  # to the admin sign-in page
        self.client.force_login(User.objects.create_user("norights", password=PASSWORD, is_staff=True))
        self.assertEqual(self.step(o, S.CONFIRMED).status_code, 403)
        self.assertEqual(o.status, S.PLACED)

    def test_changing_back_to_unpaid_clears_how_it_was_paid(self):
        o = self.order(status=S.DELIVERED)
        self.step(o, "paid", paid_by="cash")
        o.payment_status = "pending"
        o.save()
        o.refresh_from_db()
        self.assertEqual((o.paid_by, o.paid_at), ("", None))


class OrderBoardTests(PanelCase):
    url = "/admin/orders/order/"

    def names(self, r):
        return [c["o"].customer_name for c in r.context["cards"]]

    def test_tabs_counts_and_opening_tab(self):
        self.assertContains(self.client.get(self.url), "No new orders")
        self.order(name="Packed", status=S.PACKED)
        self.assertEqual(self.names(self.client.get(self.url)), ["Packed"])  # opens where there is work
        self.order(name="New")
        self.order(name="Gone", status=S.CANCELLED)
        r = self.client.get(self.url)
        self.assertEqual(self.names(r), ["New"])
        self.assertEqual({t["key"]: t["n"] for t in r.context["tabs"]},
                         {"new": 1, "packing": 1, "going": 0, "done": 0, "cancelled": 1, "all": 3})
        self.assertEqual(self.names(self.client.get(self.url + "?tab=cancelled")), ["Gone"])

    def test_search_looks_in_every_tab(self):
        o = self.order(name="Lakshmi", status=S.DELIVERED)
        self.order(name="Ravi")
        for q in ("laksh", o.number, f"#{o.number}"):
            self.assertEqual(self.names(self.client.get(self.url, {"tab": "new", "q": q})), ["Lakshmi"], q)
        self.assertContains(self.client.get(self.url, {"q": "nobody"}), "No order matches")

    def test_row_has_next_step_and_contact_links(self):
        self.order(name="Asha & Co", status=S.OUT_FOR_DELIVERY)
        r = self.client.get(self.url + "?tab=going")
        self.assertContains(r, 'data-step="delivered"')
        self.assertContains(r, 'data-pay="100')
        self.assertContains(r, "https://wa.me/919000000001?text=Hello+Asha+%26+Co")
        self.assertContains(r, "maps/search/?api=1&amp;query=1+Main+Road")  # the address without the name

    def test_table_view_and_no_deleting(self):
        o = self.order()
        r = self.client.get(self.url + "?view=table")
        self.assertContains(r, 'id="result_list"')
        self.assertNotContains(r, "delete_selected")
        self.assertEqual(self.client.get(self.url + "?status__exact=placed").status_code, 200)
        self.assertEqual(self.client.post(reverse("admin:orders_order_delete", args=[o.pk]), {"post": "yes"}).status_code, 403)
        self.assertTrue(Order.objects.filter(pk=o.pk).exists())

    def test_download_ticked_orders_from_a_tab(self):
        o = self.order(status=S.PACKED)
        r = self.client.post(self.url + "?tab=packing", {"action": "download_labels", "_selected_action": [o.pk]})
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_pages(self):
        for i in range(27):
            self.order(name=f"C{i}")
        r = self.client.get(self.url + "?tab=new&page=2")
        self.assertEqual(len(self.names(r)), 2)
        self.assertContains(r, "Page 2 of 2")


class StockAndPriceTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.p = product(stock="10", price="50")
        self.save_url, self.prices = reverse("admin:catalog_product_stock_save"), reverse("admin:catalog_product_prices")

    def save(self, **data):
        r = self.client.post(self.save_url, {"product": self.p.pk, **data})
        self.p.refresh_from_db()
        return r.json()

    def test_plus_minus_number_and_switch(self):
        self.assertEqual(self.save(add="1")["stock"], "11")
        self.assertEqual(self.save(stock="2.5")["label"], "Low")
        self.assertEqual(self.save(add="-5")["label"], "Out of stock")  # stops at 0
        self.assertEqual(self.p.stock, 0)
        self.save(available="0")
        self.assertFalse(self.p.is_available)
        self.assertIn("until you add a number", self.save(available="1")["message"])

    def test_wrong_numbers_change_nothing(self):
        for bad in ("", "abc", "-1", "NaN", "Infinity", "1.234", "1e9"):
            r = self.save(stock=bad)
            self.assertEqual((r["ok"], r["stock"]), (False, "10"), bad)
        self.assertFalse(self.save(add="x")["ok"])

    def test_stock_page_filters(self):
        product("Onion", stock="1")
        url = reverse("admin:catalog_product_stock")
        self.assertContains(self.client.get(url), "Tomato")
        r = self.client.get(url, {"show": "low"})
        self.assertEqual([x["p"].name for x in r.context["rows"]], ["Onion"])
        self.assertEqual([x["p"].name for x in self.client.get(url, {"q": "toma"}).context["rows"]], ["Tomato"])

    def test_prices_saved_together_and_only_the_changed_ones(self):
        onion = product("Onion", price="40")
        Product.objects.filter(pk=onion.pk).update(price=45)  # changed by someone else after the page was opened
        r = self.client.post(self.prices, {f"price_{self.p.pk}": "52.50", f"old_{self.p.pk}": "50",
                                           f"price_{onion.pk}": "40", f"old_{onion.pk}": "40"})
        self.assertRedirects(r, self.prices)
        self.p.refresh_from_db()
        onion.refresh_from_db()
        self.assertEqual((self.p.price, onion.price), (Decimal("52.50"), 45))

    def test_one_wrong_price_saves_nothing_and_keeps_what_was_typed(self):
        onion = product("Onion", price="40")
        r = self.client.post(self.prices, {f"price_{self.p.pk}": "60", f"old_{self.p.pk}": "50",
                                           f"price_{onion.pk}": "0", f"old_{onion.pk}": "40"})
        self.assertContains(r, "can&#x27;t be 0")
        self.assertContains(r, 'value="60"')
        self.p.refresh_from_db()
        self.assertEqual(self.p.price, 50)

    def test_add_with_the_short_form(self):
        url = reverse("admin:catalog_product_add")
        self.assertContains(self.client.get(url), "More options")
        self.client.post(url, {"name": "Beetroot", "category": self.p.category_id, "price": "35", "unit_size": "1", "unit": "kg",
                               "stock": "5", "is_available": "on", "is_active": "on", "gst_rate": "0"})
        self.assertEqual(Product.objects.get(name="Beetroot").slug, "beetroot")

    def test_copy_is_hidden_keeps_photo_and_saves_only_when_asked(self):
        Product.objects.filter(pk=self.p.pk).update(image="products/tomato.jpg", gst_rate=5, hsn_code="0702")
        r = self.client.get(reverse("admin:catalog_product_copy_product", args=[self.p.pk]))
        page = self.client.get(r.url)
        self.assertContains(page, "Copied from")
        self.assertEqual(Product.objects.count(), 1)
        initial = page.context["adminform"].form.initial
        self.assertEqual((initial["hsn_code"], initial["is_active"], initial["stock"]), ("0702", False, 0))
        self.client.post(r.url, {"name": "Tomato", "category": self.p.category_id, "price": "240", "unit_size": "5",
                                 "unit": "kg", "stock": "3", "is_available": "on", "gst_rate": "5", "hsn_code": "0702"})
        new = Product.objects.exclude(pk=self.p.pk).get()
        self.assertEqual((new.image.name, new.is_active, new.slug), ("products/tomato.jpg", False, "tomato-2"))


class SalesReportTests(PanelCase):
    url = "/admin/orders/order/sales/"

    def test_totals_money_and_top_products(self):
        tea, rice = product("Tea", price="50"), product("Rice", price="100")
        a = self.order(total="200", items=[(rice, 2)], status=S.OUT_FOR_DELIVERY)
        b = self.order(total="50", items=[(tea, 1)], status=S.READY_FOR_PICKUP, fulfilment="pickup")
        self.order(total="999", status=S.CANCELLED)
        self.order(total="50", items=[(tea, 1)])
        self.step(a, S.DELIVERED, paid_by="cash")
        self.step(b, S.COLLECTED, paid_by="upi")
        d = self.client.get(self.url).context["d"]
        self.assertEqual((d["total"], d["n"], d["cancelled"], d["pickups"]), (300, 3, 1, 1))
        self.assertEqual([(r["key"], r["n"], r["total"]) for r in d["received"]], [("cash", 1, 200), ("upi", 1, 50)])
        self.assertEqual((d["unpaid"], d["n_unpaid"]), (50, 1))
        self.assertEqual([(p["name"], p["qty"], p["total"]) for p in d["products"]], [("Rice", 2, 200), ("Tea", 2, 100)])
        self.assertEqual(sum(b[2] for b in d["bars"]), 300)

    def test_periods_and_money_counted_on_the_day_it_was_paid(self):
        o = self.order(total="80", status=S.OUT_FOR_DELIVERY)
        last_month = timezone.localtime() - dt.timedelta(days=40)
        Order.objects.filter(pk=o.pk).update(created_at=last_month)
        self.step(o, S.DELIVERED, paid_by="cash")
        now = self.client.get(self.url, {"period": "month"}).context["d"]
        self.assertEqual((now["n"], now["received_total"]), (0, 80))
        then = self.client.get(self.url, {"period": "month", "date": last_month.date().isoformat()}).context["d"]
        self.assertEqual((then["n"], then["total"], then["received_total"]), (1, 80, 0))
        for bad in ({"period": "x", "date": "nonsense"}, {"period": "week", "date": "0001-01-01"}, {"date": "9999-12-31"}):
            self.assertEqual(self.client.get(self.url, bad).status_code, 200)

    def test_old_payments_show_as_not_recorded(self):
        self.order(status=S.DELIVERED, payment_status="paid")
        d = self.client.get(self.url).context["d"]
        self.assertIn(("Not recorded", 100), [(r["label"], r["total"]) for r in d["received"]])

    def test_excel(self):
        from openpyxl import load_workbook
        self.order(total="100", name="=1+1", items=[(product(), 2)])
        r = self.client.get(self.url, {"download": "excel"})
        self.assertIn(".xlsx", r["Content-Disposition"])
        book = load_workbook(BytesIO(r.content))
        self.assertEqual(book.sheetnames, ["Summary", "By hour", "Products", "Orders"])
        self.assertEqual(book["Summary"]["B2"].value, 100)
        name = book["Orders"]["C2"]
        self.assertEqual((name.value, name.data_type), ("=1+1", "s"))  # text, not a formula


class OpenShopTests(PanelCase):
    url = "/admin/orders/storesettings/open/"

    def test_switch(self):
        self.assertFalse(self.client.get(self.url).json()["ok"])
        self.assertTrue(self.client.post(self.url, {"open": "0"}).json()["ok"])
        self.assertFalse(StoreSettings.get().accepting_orders)
        self.assertContains(self.client.get("/admin/"), "Shop is closed")
        self.client.post(self.url, {"open": "1"})
        self.assertTrue(StoreSettings.get().accepting_orders)

    def test_settings_page_saves(self):
        url = reverse("admin:orders_storesettings_change", args=[StoreSettings.get().pk])
        form = self.client.get(url).context["adminform"].form
        data = {k: ("" if v is None else v) for k, v in form.initial.items() if k != "pickup_enabled"}
        r = self.client.post(url, {**data, "accepting_orders": "on", "delivery_enabled": "on", "delivery_charge": "25"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual((StoreSettings.get().delivery_charge, StoreSettings.get().pickup_enabled), (25, False))


class HelperAccessTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.p = product(stock="5")
        self.o = self.order(total="321")
        self.client.force_login(self.helper)

    def test_allowed_pages(self):
        for url in ["/admin/", "/admin/orders/order/", "/admin/orders/order/schedule/", "/admin/catalog/product/stock/",
                    reverse("admin:orders_order_change", args=[self.o.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertTrue(self.step(self.o, S.CONFIRMED).json()["ok"])
        self.assertEqual(self.client.get(reverse("admin:orders_order_bill", args=[self.o.pk])).status_code, 200)
        r = self.client.post(reverse("admin:catalog_product_stock_save"), {"product": self.p.pk, "add": 1})
        self.assertEqual(r.json()["stock"], "6")

    def test_owner_only_pages_are_refused(self):
        for url in ["/admin/orders/order/sales/", "/admin/orders/order/sales/?download=excel", "/admin/catalog/product/prices/",
                    "/admin/catalog/product/", reverse("admin:catalog_product_change", args=[self.p.pk]), "/admin/catalog/category/",
                    "/admin/accounts/profile/", "/admin/auth/user/", "/admin/auth/group/", "/admin/orders/storesettings/1/change/"]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post("/admin/orders/storesettings/open/", {"open": "0"}).status_code, 403)
        self.assertEqual(self.client.post("/admin/catalog/product/prices/", {f"price_{self.p.pk}": "1"}).status_code, 403)
        self.assertTrue(StoreSettings.get().accepting_orders)

    def test_dashboard_and_schedule_hide_sales(self):
        r = self.client.get("/admin/")
        self.assertNotContains(r, "Sales today")
        self.assertNotContains(r, "Week total")
        self.assertNotContains(r, "data-shop-open")
        for hidden in ("Sales report", "Store settings", "Staff logins", "Customers", "Today's prices", "Today&#x27;s prices"):
            self.assertNotContains(r, hidden)
        self.assertNotContains(self.client.get("/admin/orders/order/schedule/"), "Order value")


class StaffLoginTests(PanelCase):
    def form(self, **kw):
        return {"username": "priya", "first_name": "Priya", "role": "helper", "password1": "Sunny-fields-88",
                "password2": "Sunny-fields-88", **kw}

    def test_owner_adds_a_helper_who_can_sign_in(self):
        r = self.client.post("/admin/auth/user/add/", self.form())
        u = User.objects.get(username="priya")
        self.assertRedirects(r, reverse("admin:auth_user_change", args=[u.pk]))
        self.assertEqual((u.is_staff, u.is_superuser, [g.name for g in u.groups.all()]), (True, False, ["Helpers"]))
        self.client.logout()
        self.assertTrue(self.client.login(username="priya", password="Sunny-fields-88"))
        self.assertEqual(self.client.get("/admin/orders/order/").status_code, 200)

    def test_change_role_and_list_without_customers(self):
        r = self.client.get("/admin/auth/user/")
        self.assertContains(r, "helper")
        self.assertNotContains(r, "Ravi Kumar")
        url = reverse("admin:auth_user_change", args=[self.helper.pk])
        self.assertContains(self.client.get(url), '<option value="helper" selected')
        self.client.post(url, {"username": "helper", "role": "none", "is_active": "on"})
        self.helper.refresh_from_db()
        self.assertEqual((self.helper.is_staff, self.helper.groups.count()), (False, 0))

    def test_owner_cannot_lock_themselves_out(self):
        self.client.post(reverse("admin:auth_user_change", args=[self.owner.pk]), {"username": "owner", "role": "helper"})
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_superuser and self.owner.is_active and self.owner.is_staff)

    def test_group_permissions(self):
        self.assertEqual(sorted(Group.objects.get(name="Helpers").permissions.values_list("codename", flat=True)),
                         ["change_order", "change_stock", "view_order", "view_orderitem"])


class CategoryStillWorks(PanelCase):
    def test_pages(self):
        Category.objects.create(name="Fruits")
        for url in ["/admin/catalog/category/", "/admin/catalog/product/", "/admin/auth/user/add/", "/admin/auth/group/", "/admin/accounts/profile/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class BreadcrumbTests(PanelCase):
    def trail(self, url):
        html = self.client.get(url).content.decode()
        nav = html[html.index('<nav class="mf-crumbs"'):]
        nav = nav[nav.index("<ol>"):nav.index("</ol>")]
        nav = re.sub(r'<span class="material-symbols-outlined[^>]*>.*?</span>', "", nav)
        return [unescape(x) for x in (re.sub(r"<[^>]+>", "", li).strip() for li in nav.split("</li>")) if x]

    def test_follow_the_menu_without_repeats(self):
        StoreSettings.objects.get_or_create(pk=1)
        o, p = self.order(), product(name="Beans")
        num = f"#{o.number}"
        for url, want in {
            "/admin/": ["Dashboard"],
            "/admin/orders/order/": ["Dashboard", "Orders"],
            f"/admin/orders/order/{o.pk}/change/": ["Dashboard", "Orders", num],
            f"/admin/orders/order/{o.pk}/history/": ["Dashboard", "Orders", num, "History"],
            "/admin/orders/order/schedule/": ["Dashboard", "Delivery schedule"],
            "/admin/orders/order/sales/": ["Dashboard", "Sales report"],
            "/admin/catalog/product/stock/": ["Dashboard", "Stock"],
            "/admin/catalog/product/": ["Dashboard", "Products"],
            "/admin/catalog/product/add/": ["Dashboard", "Products", "Add product"],
            f"/admin/catalog/product/{p.pk}/change/": ["Dashboard", "Products", str(p)],
            f"/admin/catalog/product/{p.pk}/delete/": ["Dashboard", "Products", str(p), "Delete"],
            f"/admin/orders/storesettings/1/change/": ["Dashboard", "Store settings"],
            "/admin/auth/user/add/": ["Dashboard", "Staff logins", "Add user"],
            "/admin/password_change/": ["Dashboard", "Password change"],
        }.items():
            self.assertEqual(self.trail(url), want, url)
            self.assertNotContains(self.client.get(url), "{#", msg_prefix=url)  # template notes must not show
