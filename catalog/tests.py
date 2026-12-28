import os
from decimal import Decimal

from django.contrib.auth.models import User
from django.template import Context, Template
from django.test import RequestFactory, TestCase
from django.urls import reverse

from .models import Category, Product
from .templatetags.shop import rupees


def make_product(category, name="Tomato", **kw):
    data = {"category": category, "name": name, "price": Decimal("50"), "stock": Decimal("10")}
    data.update(kw)
    return Product.objects.create(**data)


class ModelTests(TestCase):
    def setUp(self):
        self.veg = Category.objects.create(name="Vegetables")

    def test_slugs_are_created_and_unique(self):
        a = make_product(self.veg, "Tomato")
        b = make_product(self.veg, "Tomato")
        self.assertEqual(self.veg.slug, "vegetables")
        self.assertEqual(a.slug, "tomato")
        self.assertEqual(b.slug, "tomato-2")

    def test_unit_label(self):
        p = make_product(self.veg, unit_size=Decimal("500"), unit="g")
        self.assertEqual(p.unit_label, "500 g")
        self.assertEqual(make_product(self.veg, "Oil", unit_size=Decimal("1.50"), unit="L").unit_label, "1.5 litre")

    def test_in_stock(self):
        self.assertTrue(make_product(self.veg).in_stock)
        self.assertFalse(make_product(self.veg, "A", stock=Decimal("0")).in_stock)
        self.assertFalse(make_product(self.veg, "B", is_available=False).in_stock)

    def test_discount_percent(self):
        self.assertEqual(make_product(self.veg, mrp=Decimal("60")).discount_percent, 17)
        self.assertEqual(make_product(self.veg, "X", mrp=Decimal("40")).discount_percent, 0)
        self.assertEqual(make_product(self.veg, "Y").discount_percent, 0)


class RupeesFilterTests(TestCase):
    def test_formats(self):
        self.assertEqual(rupees(Decimal("50")), "₹50")
        self.assertEqual(rupees(Decimal("51.21")), "₹51.21")
        self.assertEqual(rupees(Decimal("1234.5")), "₹1,234.50")
        self.assertEqual(rupees(Decimal("1234567")), "₹12,34,567")
        self.assertEqual(rupees(None), None)

    def test_query_with_keeps_other_params(self):
        request = RequestFactory().get("/products/", {"q": "dal", "page": "2"})
        out = Template("{% load shop %}{% query_with page=3 %}").render(Context({"request": request}))
        self.assertIn("q=dal", out)
        self.assertIn("page=3", out)


class StorefrontTests(TestCase):
    def setUp(self):
        self.veg = Category.objects.create(name="Vegetables")
        self.hidden_cat = Category.objects.create(name="Hidden", is_active=False)
        self.tomato = make_product(self.veg, "Tomato", is_featured=True)
        self.onion = make_product(self.veg, "Onion", price=Decimal("45"), stock=Decimal("0"))
        self.secret = make_product(self.veg, "Secret Item", is_active=False)
        self.in_hidden = make_product(self.hidden_cat, "Hidden Cat Item")

    def test_home(self):
        r = self.client.get(reverse("catalog:home"))
        self.assertContains(r, "Tomato")
        self.assertNotContains(r, "Secret Item")

    def test_product_list_hides_inactive(self):
        r = self.client.get(reverse("catalog:products"))
        self.assertContains(r, "Tomato")
        self.assertContains(r, "Onion")
        self.assertNotContains(r, "Secret Item")
        self.assertNotContains(r, "Hidden Cat Item")

    def test_search(self):
        r = self.client.get(reverse("catalog:products"), {"q": "tom"})
        self.assertContains(r, "Tomato")
        self.assertNotContains(r, "Onion")
        r = self.client.get(reverse("catalog:products"), {"q": "vegetables"})
        self.assertContains(r, "Onion")

    def test_in_stock_filter_and_sort(self):
        r = self.client.get(reverse("catalog:products"), {"in_stock": "1"})
        self.assertNotContains(r, "Onion")
        r = self.client.get(reverse("catalog:products"), {"sort": "price_low"})
        names = [p.name for p in r.context["page"].object_list]
        self.assertEqual(names, ["Onion", "Tomato"])
        r = self.client.get(reverse("catalog:products"), {"sort": "bogus", "page": "999"})
        self.assertEqual(r.status_code, 200)

    def test_home_rails_and_deals(self):
        make_product(self.veg, "Carrot", mrp=Decimal("80"))
        r = self.client.get(reverse("catalog:home"))
        rails = r.context["rails"]
        self.assertEqual([c.name for c, _, _ in rails], ["Vegetables"])  # hidden category left out
        self.assertEqual([p.name for p in r.context["deals"]], ["Carrot"])
        self.assertNotContains(r, "Hidden Cat Item")

    def test_categories_page(self):
        r = self.client.get(reverse("catalog:categories"))
        self.assertContains(r, "Vegetables")
        self.assertNotContains(r, ">Hidden<")
        counts = {c.name: c.n for c in r.context["categories"]}
        self.assertEqual(counts["Vegetables"], 2)  # Tomato, Onion (inactive Secret Item not counted)

    def test_category_page(self):
        self.assertContains(self.client.get(self.veg.get_absolute_url()), "Tomato")
        self.assertEqual(self.client.get(reverse("catalog:category", args=["hidden"])).status_code, 404)

    def test_product_detail(self):
        r = self.client.get(self.tomato.get_absolute_url())
        self.assertContains(r, "₹50")
        self.assertContains(r, "In stock")
        self.assertContains(self.client.get(self.onion.get_absolute_url()), "out of stock")
        self.assertEqual(self.client.get(self.secret.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.in_hidden.get_absolute_url()).status_code, 404)


class ShopMapTests(TestCase):
    def test_map_and_directions_on_home(self):
        with self.settings(STORE_LOCATION="9.1327732,78.1668264"):
            page = self.client.get(reverse("catalog:home"))
        self.assertContains(page, 'src="https://www.google.com/maps?q=9.1327732%2C78.1668264&amp;z=17&amp;hl=en&amp;output=embed"')
        self.assertContains(page, "maps/dir/?api=1&amp;destination=9.1327732%2C78.1668264")

    def test_no_map_without_a_location(self):
        with self.settings(STORE_LOCATION=""):
            self.assertNotContains(self.client.get(reverse("catalog:home")), "google.com/maps")


class PolicyTests(TestCase):
    def test_every_policy_opens_in_both_languages_and_is_linked(self):
        from .policies import POLICIES
        home = self.client.get(reverse("catalog:home"))
        for lang in ("en", "ta"):
            self.client.cookies["lang"] = lang
            for slug in POLICIES:
                url = reverse("catalog:policy", args=[slug])
                self.assertContains(home, f'href="{url}"')
                page = self.client.get(url)
                self.assertContains(page, 'aria-current="page"')
                self.assertNotContains(page, "%(")  # every value was filled in
        self.assertEqual(self.client.get("/policies/nope/").status_code, 404)

    def test_all_policy_text_has_tamil(self):
        from django.utils import translation
        from .policies import POLICIES
        for icon, title, summary, sections in POLICIES.values():
            for text in [title, summary, *(t for h, lines in sections for t in (h, *lines))]:
                with translation.override("en"):
                    english = str(text)
                with translation.override("ta"):
                    self.assertNotEqual(str(text), english)

    def test_delivery_page_follows_store_settings(self):
        from orders.models import StoreSettings
        store = StoreSettings.get()
        store.delivery_charge = 45
        store.save()
        self.assertContains(self.client.get(reverse("catalog:policy", args=["delivery"])), "Delivery charge: ₹45")


class AdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.test", "x-Test-pass-123")
        self.veg = Category.objects.create(name="Vegetables")
        make_product(self.veg)

    def test_admin_requires_login(self):
        r = self.client.get(reverse("admin:catalog_product_changelist"))
        self.assertEqual(r.status_code, 302)

    def test_admin_pages_load(self):
        self.client.force_login(self.admin)
        for name in ["admin:index", "admin:catalog_product_changelist", "admin:catalog_product_add",
                     "admin:catalog_category_changelist"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        r = self.client.get(reverse("admin:catalog_product_changelist"), {"stock_status": "out"})
        self.assertEqual(r.status_code, 200)

    def test_bulk_out_of_stock_action(self):
        self.client.force_login(self.admin)
        p = Product.objects.get()
        self.client.post(reverse("admin:catalog_product_changelist"),
                         {"action": "mark_out_of_stock", "_selected_action": [p.pk]})
        p.refresh_from_db()
        self.assertFalse(p.is_available)


class ImageResizeTests(TestCase):
    def test_large_upload_is_shrunk(self):
        import shutil
        import tempfile
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image

        media = tempfile.mkdtemp()
        try:
            with override_settings(MEDIA_ROOT=media):
                buf = BytesIO()
                Image.new("RGBA", (2000, 1000), (200, 50, 50, 255)).save(buf, "PNG")
                upload = SimpleUploadedFile("big.png", buf.getvalue(), content_type="image/png")
                p = make_product(Category.objects.create(name="Veg"), image=upload)
                with Image.open(p.image.path) as img:
                    self.assertEqual(img.size, (800, 400))
                    self.assertEqual(img.format, "JPEG")
        finally:
            shutil.rmtree(media, ignore_errors=True)


class CreditsAndSeedTests(TestCase):
    def test_credits_page_lists_photos(self):
        r = self.client.get(reverse("catalog:credits"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tomato")
        self.assertContains(r, "CC BY-SA")  # attribution-required photo is credited


class SearchAndFilterTests(TestCase):
    def setUp(self):
        self.veg = Category.objects.create(name="Vegetables", slug="vegetables")
        self.tomato = make_product(self.veg, "Tomato", price=Decimal("40"), mrp=Decimal("50"), stock=10)
        self.onion = make_product(self.veg, "Onion", price=Decimal("30"), stock=0)
        self.paneer = make_product(self.veg, "Paneer", price=Decimal("120"), stock=5)
        make_product(self.veg, "Tomato Hidden", is_active=False)

    def test_suggest_returns_matching_visible_products(self):
        data = self.client.get(reverse("catalog:suggest"), {"q": "tom"}).json()
        names = [p["name"] for p in data["products"]]
        self.assertEqual(names, ["Tomato"])
        self.assertEqual(data["products"][0]["price"], "₹40")
        self.assertEqual(data["products"][0]["mrp"], "₹50")

    def test_suggest_empty_query_gives_popular_list(self):
        data = self.client.get(reverse("catalog:suggest")).json()
        self.assertEqual(data["products"], [])
        self.assertIn("popular", data)

    def test_listing_filters(self):
        url = reverse("catalog:products")
        names = lambda r: [p.name for p in r.context["page"].object_list]
        self.assertEqual(names(self.client.get(url, {"in_stock": "1"})), ["Paneer", "Tomato"])
        self.assertEqual(names(self.client.get(url, {"offer": "1"})), ["Tomato"])
        self.assertEqual(names(self.client.get(url, {"price": "o100"})), ["Paneer"])
        self.assertEqual(names(self.client.get(url, {"price": "u50", "sort": "price_high"})), ["Tomato", "Onion"])
        # unknown values are ignored instead of failing
        self.assertEqual(len(names(self.client.get(url, {"price": "bad", "sort": "bad"}))), 3)

    def test_home_shows_delivery_promise(self):
        r = self.client.get(reverse("catalog:home"))
        self.assertContains(r, "Within 5 km of the shop")
        self.assertContains(r, 'data-search')


class LanguageTests(TestCase):
    """English by default; the EN | தமிழ் switch shows the shop (not the admin) in Tamil."""

    def setUp(self):
        self.veg = Category.objects.create(name="Vegetables", name_ta="காய்கறிகள்")
        self.tomato = make_product(self.veg, name_ta="தக்காளி")

    def test_english_is_default_even_for_tamil_browsers(self):
        r = self.client.get(reverse("catalog:product", args=[self.tomato.slug]), HTTP_ACCEPT_LANGUAGE="ta")
        self.assertContains(r, '<html lang="en"')
        self.assertContains(r, "Tomato")
        self.assertContains(r, 'href="/language/ta/?next=')

    def test_switch_remembers_choice_and_returns_to_page(self):
        page = reverse("catalog:product", args=[self.tomato.slug])
        r = self.client.get(reverse("catalog:set_language", args=["ta"]) + f"?next={page}")
        self.assertRedirects(r, page, fetch_redirect_response=False)
        self.assertEqual(r.cookies["lang"].value, "ta")
        r = self.client.get(page)
        self.assertContains(r, '<html lang="ta"')
        self.assertContains(r, "தக்காளி")
        self.assertContains(r, "1 கிலோ")
        # and back to English
        self.client.get(reverse("catalog:set_language", args=["en"]))
        self.assertContains(self.client.get(page), "Tomato")

    def test_switch_ignores_unknown_language_and_outside_links(self):
        r = self.client.get(reverse("catalog:set_language", args=["fr"]) + "?next=https://evil.example/")
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.assertEqual(r.cookies["lang"].value, "en")

    def test_tamil_name_falls_back_to_english_when_empty(self):
        plain = make_product(self.veg, name="Okra")
        self.client.cookies["lang"] = "ta"
        self.assertContains(self.client.get(plain.get_absolute_url()), "Okra")

    def test_search_finds_tamil_names(self):
        r = self.client.get(reverse("catalog:suggest"), {"q": "தக்காளி"})
        self.assertEqual([p["url"] for p in r.json()["products"]], [self.tomato.get_absolute_url()])
        r = self.client.get(reverse("catalog:products"), {"q": "தக்காளி"})
        self.assertContains(r, self.tomato.get_absolute_url())

    def test_admin_stays_english(self):
        self.client.cookies["lang"] = "ta"
        self.assertContains(self.client.get("/admin/login/"), '<html lang="en"')


class ErrorPageTests(TestCase):
    """The shop's own 404 / 403 / 500 pages (DEBUG is off in tests, as on the live site)."""

    def _request(self, path="/somewhere/"):
        from django.contrib.auth.models import AnonymousUser
        from django.contrib.sessions.middleware import SessionMiddleware
        request = RequestFactory().get(path)
        SessionMiddleware(lambda r: None).process_request(request)
        request.user = AnonymousUser()
        return request

    def test_404_page(self):
        r = self.client.get("/no-such-page/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "find that page", status_code=404)
        self.assertContains(r, "Back to home", status_code=404)
        self.assertContains(r, 'href="/products/"', status_code=404)

    def test_404_page_in_tamil(self):
        self.client.cookies["lang"] = "ta"
        self.assertContains(self.client.get("/no-such-page/"), "பிழை 404", status_code=404)

    def test_403_page_offers_sign_in(self):
        from django.views.defaults import permission_denied
        r = permission_denied(self._request("/orders/5/"), exception=None)
        self.assertEqual(r.status_code, 403)
        html = r.content.decode()
        self.assertIn("open this page", html)
        self.assertIn("/account/signin/?next=/orders/5/", html)

    def test_csrf_failure_page(self):
        from django.test import Client
        r = Client(enforce_csrf_checks=True).post(reverse("accounts:login"), {"username": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "This page has expired", status_code=403)

    def test_500_page_needs_no_database_or_context(self):
        from unittest import mock
        from config.views import server_error
        # Even if every database query fails, the 500 page still renders.
        with mock.patch("django.db.backends.utils.CursorWrapper.execute", side_effect=Exception("db down")):
            r = server_error(self._request())
        self.assertEqual(r.status_code, 500)
        html = r.content.decode()
        self.assertIn("Something went wrong", html)
        self.assertIn("Try again", html)
        self.assertIn("css/store.css", html)

    def test_handlers_are_linked(self):
        from config import urls
        self.assertEqual(urls.handler500, "config.views.server_error")
        self.assertEqual(urls.handler404, "django.views.defaults.page_not_found")
        self.assertEqual(urls.handler403, "django.views.defaults.permission_denied")

    def test_shop_404_also_shown_while_debug_is_on(self):
        from django.test import override_settings
        with override_settings(DEBUG=True):
            r = self.client.get("/sample")
            self.assertContains(r, "Back to home", status_code=404)
            self.assertNotContains(r, "DEBUG = True", status_code=404)
            # ?debug404 still shows Django's page with the URL list
            self.assertContains(self.client.get("/sample?debug404"), "DEBUG = True", status_code=404)
