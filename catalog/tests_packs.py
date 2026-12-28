"""Pack sizes: one card per item, a size picker, and the product list loader."""
import os
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .management.commands.seed_catalog import LISTS, read_list
from .models import Category, Product
from .packs import one_per_item


class PackTests(TestCase):
    def setUp(self):
        self.rice = Category.objects.create(name="Rice")
        self.main = self.make(5, 325)
        self.small = self.make(1, 68, pack_of=self.main)
        self.big = self.make(25, 1550, pack_of=self.main)
        self.other = self.make(1, 55, name="Idli Rice")

    def make(self, size, price, name="Ponni Rice", **kw):
        return Product.objects.create(category=self.rice, name=name, unit_size=Decimal(size), unit="kg", price=Decimal(price),
                                      **{"stock": Decimal(10), **kw})

    def shown(self, **query):
        return list(self.client.get(reverse("catalog:products"), query).context["page"].object_list)

    def test_one_card_per_item_with_all_sizes(self):
        shown = self.shown()
        self.assertEqual({p.pk for p in shown}, {self.main.pk, self.other.pk})
        card = next(p for p in shown if p.pk == self.main.pk)
        self.assertEqual(card.packs, [self.small, self.main, self.big])  # smallest first
        self.assertEqual(next(p for p in shown if p.pk == self.other.pk).packs, [])
        self.assertContains(self.client.get(reverse("catalog:products")), "data-pack-select", count=1)

    def test_filter_shows_the_size_that_fits(self):
        self.assertIn(self.small, self.shown(price="50-100"))
        self.assertNotIn(self.main, self.shown(price="50-100"))

    def test_sold_out_main_size_gives_way(self):
        Product.objects.filter(pk=self.main.pk).update(stock=0)
        self.assertIn(self.small, self.shown())
        Product.objects.update(stock=0)
        self.assertEqual(one_per_item(Product.objects.visible()).count(), 2)  # still one card, "Sold out"

    def test_hidden_size_is_not_offered(self):
        Product.objects.filter(pk=self.big.pk).update(is_active=False)
        self.assertNotContains(self.client.get(self.main.get_absolute_url()), "25 kg")

    def test_home_categories_and_suggestions_count_items(self):
        home = self.client.get(reverse("catalog:home"))
        self.assertEqual(home.context["rails"][0][2], 2)
        self.assertEqual(self.client.get(reverse("catalog:categories")).context["categories"][0].n, 2)
        found = self.client.get(reverse("catalog:suggest"), {"q": "rice"}).json()["products"]
        self.assertEqual(len(found), 2)

    def test_categories_follow_display_order(self):
        Category.objects.create(name="First", display_order=0)
        Category.objects.filter(pk=self.rice.pk).update(display_order=5)
        names = [c.name for c in self.client.get(reverse("catalog:categories")).context["categories"]]
        self.assertEqual(names, ["First", "Rice"])

    def test_product_page_links_to_other_sizes_and_not_as_related(self):
        r = self.client.get(self.small.get_absolute_url())
        self.assertContains(r, self.big.get_absolute_url())
        self.assertEqual([p.pk for p in r.context["related"]], [self.other.pk])

    def test_each_size_is_its_own_cart_line(self):
        for p in (self.small, self.big):
            self.client.post(reverse("orders:cart_update"), {"product": p.pk, "action": "add"})
        r = self.client.get(reverse("orders:cart"))
        self.assertEqual({line.product.pk for line in r.context["lines"]}, {self.small.pk, self.big.pk})

    def test_sizes_always_point_to_the_main_one(self):
        extra = self.make(10, 640, pack_of=self.small)
        self.assertEqual(extra.pack_of_id, self.main.pk)
        self.main.pack_of = self.small  # a circle: ignored
        self.main.save()
        self.assertIsNone(self.main.pack_of_id)

    def test_deleting_the_main_size_keeps_the_rest_together(self):
        self.main.delete()
        self.small.refresh_from_db()
        self.big.refresh_from_db()
        self.assertIsNone(self.small.pack_of_id)
        self.assertEqual(self.big.pack_of_id, self.small.pk)

    def test_unit_label_plural(self):
        self.assertEqual(Product(unit_size=Decimal("6"), unit="pc").unit_label, "6 pieces")
        self.assertEqual(Product(unit_size=Decimal("1"), unit="pc").unit_label, "1 piece")

    def test_admin_add_a_size_and_shared_name(self):
        self.client.force_login(User.objects.create_superuser("owner", password="x"))
        url = reverse("admin:catalog_product_add")
        r = self.client.get(url, {"copy": self.small.pk, "size": 1})
        self.assertContains(r, "Another size of Ponni Rice")
        self.assertEqual(r.context["adminform"].form.initial["pack_of"], self.main.pk)
        form = {"name": "Ponni Rice Gold", "category": self.rice.pk, "price": "330", "unit_size": "5", "unit": "kg", "stock": "4",
                "is_available": "on", "is_active": "on", "gst_rate": "5", "slug": self.main.slug}
        r = self.client.post(reverse("admin:catalog_product_change", args=[self.main.pk]), form, follow=True)
        self.assertContains(r, "The 2 other sizes")
        self.big.refresh_from_db()
        self.assertEqual((self.big.name, self.big.price), ("Ponni Rice Gold", Decimal("1550")))


    def test_new_photo_reaches_the_sizes_that_shared_the_old_one(self):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        Product.objects.filter(pk__in=[self.main.pk, self.small.pk]).update(image="products/old.jpg")
        Product.objects.filter(pk=self.big.pk).update(image="products/own.jpg")  # this size has its own photo
        buf = BytesIO(); Image.new("RGB", (20, 20), "red").save(buf, "JPEG")
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.client.force_login(User.objects.create_superuser("owner", password="x"))
        form = {"name": "Ponni Rice", "category": self.rice.pk, "price": "325", "unit_size": "5", "unit": "kg", "stock": "10",
                "is_available": "on", "is_active": "on", "gst_rate": "5", "slug": self.main.slug,
                "image": SimpleUploadedFile("new.jpg", buf.getvalue(), "image/jpeg")}
        with override_settings(MEDIA_ROOT=media):
            r = self.client.post(reverse("admin:catalog_product_change", args=[self.main.pk]), form, follow=True)
        self.assertContains(r, "The photo of the 1 other size of Ponni Rice changed too.")
        for p in (self.main, self.small, self.big):
            p.refresh_from_db()
        self.assertIn("new", self.main.image.name)
        self.assertEqual(self.small.image.name, self.main.image.name)
        self.assertEqual(self.big.image.name, "products/own.jpg")
        # The card's size list carries each size's photo, so picking a size shows it
        self.assertContains(self.client.get(reverse("catalog:products")), f'data-img="/media/{self.big.image.name}"')


class ProductListTests(TestCase):
    def test_all_prices_can_be_saved_at_once(self):
        c = Category.objects.create(name="Many")
        Product.objects.bulk_create([Product(category=c, name=f"P{i}", slug=f"p{i}", price=10) for i in range(600)])
        self.client.force_login(User.objects.create_superuser("owner", password="x"))
        data = {f"{k}_{p.pk}": v for p in Product.objects.all() for k, v in (("price", "11"), ("old", "10"))}
        self.client.post(reverse("admin:catalog_product_prices") + "?cat=all", data)
        self.assertEqual(Product.objects.filter(price=11).count(), 600)

    def test_list_is_right(self):
        for name, at_least in (("maligai", 300), ("sivaram", 80)):
            groups = read_list(LISTS[name])
            self.assertGreater(sum(len(items) for _c, items in groups), at_least)
            for c, items in groups:
                for i in items:
                    self.assertTrue(i.name_ta, i.name)
                    self.assertRegex(i.hsn, r"^\d{4}$", i.name)

    def test_load_twice_keeps_changes(self):
        media = tempfile.mkdtemp()
        try:
            with override_settings(MEDIA_ROOT=media), open(os.devnull, "w") as quiet:
                old = Category.objects.create(name="Spices & Masala", slug="spices-masala")
                Product.objects.create(category=old, name="Turmeric Powder", unit_size=100, unit="g", price=33, stock=7)
                call_command("seed_catalog", "--list", "maligai", stdout=quiet)
                total = Product.objects.count()
                mine = Product.objects.get(name="Turmeric Powder", unit_size=100)
                self.assertEqual((mine.price, mine.stock, mine.category.name), (33, 7, "Masala Powders"))
                self.assertFalse(Product.objects.filter(image="").exists())
                self.assertFalse(Category.objects.filter(image="").exists())
                self.assertFalse(Category.objects.filter(name="Spices & Masala").exists())
                call_command("seed_catalog", "--list", "maligai", stdout=quiet)
                self.assertEqual(Product.objects.count(), total)
                self.assertEqual(self.client.get("/").status_code, 200)
                # The shop's own list as the whole shop: the samples are hidden, not deleted
                rajma = Product.objects.get(name="Rajma", unit_size=500)
                call_command("seed_catalog", "--only", stdout=quiet)
                self.assertGreater(Product.objects.count(), total)  # new ones added, none deleted
                shown = Product.objects.filter(is_active=True)
                self.assertTrue(shown.filter(name="Vel Mark Rice", unit_size=26).exists())
                self.assertFalse(shown.filter(name="Tomato").exists())
                self.assertEqual(Product.objects.get(name="Rajma", unit_size=1).pack_of, rajma)  # new size joins the old one
                self.assertEqual(rajma.__class__.objects.get(pk=rajma.pk).category.name, "Dhal & Pulses")
                self.assertEqual(set(Category.objects.filter(is_active=True).values_list("name", flat=True)),
                                 {"Rice", "Dhal & Pulses", "Oil", "Masala", "Flour, Rava & Salt", "Tea & Health Drinks",
                                  "Soap & Personal Care", "Noodles & Milk Products"})
                self.assertEqual(self.client.get("/").status_code, 200)
        finally:
            shutil.rmtree(media, ignore_errors=True)
