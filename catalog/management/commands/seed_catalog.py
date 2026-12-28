"""Load a product list, with sample prices and stock.

Usage:  python manage.py seed_catalog                  (add what is missing from the shop's list)
        python manage.py seed_catalog --only           (... and hide every product and category not on the list)
        python manage.py seed_catalog --list maligai   (the big sample maligai kadai list instead)
        python manage.py seed_catalog --check          (only check the list for mistakes)

The lists are in catalog/data: sivaram.txt (the shop's own products, from its sheet) and maligai.txt (a big
sample list). Easy to read and to change. Safe to run again: a product (same name and size) or category that
is already in the shop keeps its price, stock and texts; only a missing photo is added. With --only, products
on the list are also shown again and moved to the list's category; hidden ones are not deleted.
Products you deleted or renamed come back, so once the shop is in use, add products in the admin instead.

ALL PRICES, STOCK NUMBERS, GST RATES AND HSN CODES ARE SAMPLES. Correct them before taking real orders.
Photos: catalog/sample_images (free-licence photos, see credits.json), else a drawn pack from catalog/pack_images.
"""
import re
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from zlib import crc32

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from catalog.models import Category, Product

CATALOG = Path(__file__).resolve().parents[2]
LISTS = {"sivaram": CATALOG / "data" / "sivaram.txt", "maligai": CATALOG / "data" / "maligai.txt"}
LIST_FILE, PHOTOS, PACKS = LISTS["sivaram"], CATALOG / "sample_images", CATALOG / "pack_images"

ICONS = {
    "Vegetables": "🥕", "Fruits": "🍎", "Rice & Grains": "🍚", "Millets": "🌾", "Dal & Pulses": "🫘", "Flour & Rava": "🥣",
    "Oil & Ghee": "🛢️", "Spices": "🌶️", "Masala Powders": "🍛", "Salt, Sugar & Jaggery": "🧂", "Tea, Coffee & Health Drinks": "☕",
    "Milk, Eggs & Bread": "🥚", "Dry Fruits & Nuts": "🥜", "Noodles & Breakfast": "🍜", "Pickles, Appalam & Sauces": "🫙",
    "Biscuits & Cakes": "🍪", "Snacks": "🥨", "Sweets & Chocolates": "🍬", "Cool Drinks & Juices": "🥤", "Pooja Items": "🪔",
    "Soap & Personal Care": "🧴", "Baby Care": "🍼", "Household": "🧼", "Home Needs & Stationery": "🔋",
    "Rice": "🍚", "Dhal & Pulses": "🫘", "Oil": "🛢️", "Masala": "🌶️", "Flour, Rava & Salt": "🧂", "Tea & Health Drinks": "☕",
    "Noodles & Milk Products": "🍜",
}
# The first version of the shop had 8 wide categories; these products and texts moved when the list grew.
RENAMED = {"Spices & Masala": "Spices"}
OLD_TEXTS = {"Rice, wheat, rava and more", "Toor dal, moong dal, chana and more", "Cooking oils and ghee",
             "Whole spices and masala powders", "Biscuits, namkeen and chips", "Cleaning and daily-use items",
             "Chilli, turmeric, coriander, pepper and cumin", "Tea powder, Boost, Horlicks and badam mix"}
MOVED = {"Wheat Rava": "Rice & Grains", "Turmeric Powder": "Spices", "Sambar Powder": "Spices", "Marie Biscuits": "Snacks"}

BRANDS = ["3 Roses", "5 Star", "AVT", "Aachi", "Aashirvaad", "Aavin", "Act II", "Alpenliebe", "Ambika", "Amul", "Anil", "Arasan",
          "Boost", "Bournvita", "Bovonto", "Britannia", "Bru", "Cadbury", "Cerelac", "Chakra Gold", "Chavi", "Chik", "Cinthol",
          "Clinic Plus", "Close Up", "Coca-Cola", "Colgate", "Comfort", "Cycle", "Dabur", "Dettol", "Dubar", "Everest", "Express",
          "Fevicol", "Fortune", "Frooti", "Gillette", "Glucon-D", "Gokul", "Gold Winner", "Good Knight", "Gopal", "Haldiram's",
          "Hamam", "Harpic", "Hit", "Horlicks", "Idhayam", "India Gate", "Johnson's", "KKK", "Kellogg's", "Kissan", "Kurkure", "LG",
          "Lays", "Lifebuoy", "Lion", "Lizol", "Lux", "MTR", "Maaza", "Maggi", "Maharaja", "MamyPoko", "Manchukonda", "Manna",
          "Medimix", "Meera", "Mentos", "Mysore Sandal", "Naga", "Narasus", "Nescafe", "Nestle", "Oreo", "Pampers", "Parachute",
          "Parle", "Ponds", "Pril", "Quaker", "R-Gold", "Rasna", "Real", "Red Label", "Rin", "Ruchi", "S Brand", "SS Brand", "Sakthi",
          "Singam", "Sprite", "Stayfree", "Sunfeast", "Sunland", "Sunsilk", "Surf Excel", "Surya", "Tata", "Tip Top", "Top Ramen",
          "Ujala", "Unity", "VVD Gold", "VVV Gold", "Vel Mark", "Vim", "Yippee"]
UNITS = set(Product.Unit.values)
SIZE = re.compile(r"^([\d.]+) (\w+) ([\d.]+)(?:/([\d.]+))?$")


def brand_of(name):
    return next((b for b in BRANDS if re.match(re.escape(b) + r"(?![a-z])", name)), "")


def read_list(path=LIST_FILE):
    """[(category, [product, ...]), ...] from the text file. A mistake names its line."""
    groups, seen = [], set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("== "):
                name, name_ta, text, text_ta, gst, hsn, shape = (x.strip() for x in line[3:].split("|"))
                groups.append((SimpleNamespace(name=name, name_ta=name_ta, text=text, text_ta=text_ta, gst=gst, hsn=hsn,
                                               shape=shape), []))
                continue
            cat = groups[-1][0]
            name, name_ta, sizes, photo, *extra = (x.strip() for x in line.split("|"))
            extra = extra[0].split() if extra else []
            options = dict(x.split("=") for x in extra if "=" in x)
            packs = []
            for part in sizes.split(", "):
                size, unit, price, mrp = SIZE.match(part).groups()
                assert unit in UNITS and (not mrp or D(mrp) >= D(price))
                packs.append((D(size), unit, D(price), D(mrp) if mrp else None))
            assert name not in seen and len({p[:2] for p in packs}) == len(packs)
            seen.add(name)
            groups[-1][1].append(SimpleNamespace(
                name=name, name_ta=name_ta, packs=packs, photo="" if photo == "-" else photo, star="star" in extra,
                gst=D(options.get("gst", cat.gst)), hsn=options.get("hsn", cat.hsn), shape=options.get("shape", cat.shape),
                brand=brand_of(name)))
        except (ValueError, AttributeError, AssertionError, IndexError) as error:
            raise CommandError(f"{path.name}, line {number} is not right: {line}") from error
    return groups


def photo_file(*keys):
    """The first picture that exists: photos first, then drawn packs."""
    return next((p for folder in (PHOTOS, PACKS) for key in keys if key and (p := folder / f"{key}.jpg").exists()), None)


def attach_photo(obj, *keys):
    path = None if obj.image else photo_file(*keys)
    if not path:
        return False
    with path.open("rb") as fh:
        obj.image.save(path.name, File(fh), save=True)  # upload_to adds the folder
    return True


def sample_stock(name, price):
    """A believable number that is the same on every run: fewer of the costly big packs."""
    return D(8 + crc32(f"{name}{price}".encode()) % (15 if price > 400 else 45))


class Command(BaseCommand):
    help = "Load the maligai kadai product list with sample prices and stock."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="only check the list for mistakes")
        parser.add_argument("--list", choices=sorted(LISTS), default="sivaram", help="which list to load (default: sivaram)")
        parser.add_argument("--only", action="store_true", help="hide every product and category not on the list")

    @transaction.atomic
    def handle(self, *args, **options):
        groups, only = read_list(LISTS[options["list"]]), options["only"]
        if options["check"]:
            return self.stdout.write(self.style.SUCCESS(f"The list is fine: {sum(len(p) for _, p in groups)} products."))
        for old, new in RENAMED.items():
            if not Category.objects.filter(name=new).exists():
                Category.objects.filter(name=old).update(name=new, name_ta="", description="", description_ta="")
        cats, new_cats, photos, added, sizes, listed = {}, 0, 0, 0, 0, set()
        for order, (c, _items) in enumerate(groups, start=1):
            cat, was_new = Category.objects.get_or_create(name=c.name, defaults={"display_order": order})
            if was_new or not cat.description or cat.description in OLD_TEXTS:
                cat.name_ta, cat.description, cat.description_ta, cat.icon = c.name_ta, c.text, c.text_ta, ICONS.get(c.name, "")
                cat.save()
            cats[c.name], new_cats = cat, new_cats + was_new
        if new_cats or only:  # put the old and new ones in the order of the list
            for order, (c, _items) in enumerate(groups, start=1):
                Category.objects.filter(pk=cats[c.name].pk).update(display_order=order)
                cats[c.name].display_order = order

        for c, items in groups:
            cat = cats[c.name]
            photos += attach_photo(cat, f"cat-{slugify(c.name)}", f"cat-{cat.slug}", *(i.photo for i in items), slugify(items[0].name))
            for item in items:
                main = None
                for size, unit, price, mrp in item.packs:
                    p, was_new = Product.objects.get_or_create(
                        name=item.name, unit_size=size, unit=unit,
                        defaults={"category": cat, "name_ta": item.name_ta, "brand": item.brand, "pack_of": main, "price": price,
                                  "mrp": mrp, "gst_rate": item.gst, "hsn_code": item.hsn,
                                  "stock": sample_stock(item.name, price), "is_featured": item.star and main is None})
                    if (only and p.category_id != cat.pk) or (MOVED.get(p.name) and p.category.name == MOVED[p.name]):
                        Product.objects.filter(pk=p.pk).update(category=cat)
                        p.category = cat
                    listed.add(p.pk)
                    if main and main.image and not p.image:
                        Product.objects.filter(pk=p.pk).update(image=main.image.name)  # all sizes share one picture file
                    elif not main:
                        photos += attach_photo(p, item.photo, slugify(item.name))
                    added, sizes = added + (was_new and main is None), sizes + was_new
                    main = main or (p if p.pack_of_id is None else p.pack_of)
        hidden = ""
        if only:  # the list is the whole shop: show what is on it, hide the rest (nothing is deleted)
            Product.objects.filter(pk__in=listed).update(is_active=True)
            Category.objects.filter(pk__in=[c.pk for c in cats.values()]).update(is_active=True)
            n = Product.objects.exclude(pk__in=listed).filter(is_active=True).update(is_active=False)
            m = Category.objects.exclude(pk__in=[c.pk for c in cats.values()]).filter(is_active=True).update(is_active=False)
            hidden = f" {n} product size(s) and {m} categories not on the list are now hidden."
        self.stdout.write(self.style.SUCCESS(
            f"{len(cats)} categories ready, {added} new product(s) in {sizes} size(s) added, {photos} picture(s) attached.{hidden}"))
        if sizes:
            self.stdout.write("Prices, stock, GST and HSN codes are samples: correct them before taking real orders.")
