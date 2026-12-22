from decimal import Decimal
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import get_language, pgettext_lazy
from PIL import Image, ImageOps

MAX_IMAGE_SIDE = 800  # pixels; keeps uploads small so cheap hosting stays fast


def shrink_image(field):
    """Resize an uploaded image in place so its longest side is at most MAX_IMAGE_SIDE."""
    if not field or getattr(field, "_committed", True):
        return  # nothing new uploaded
    img = Image.open(field)
    img = ImageOps.exif_transpose(img)
    if max(img.size) <= MAX_IMAGE_SIDE and img.format in ("JPEG", "PNG", "WEBP"):
        field.seek(0)
        return
    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    name = field.name.rsplit(".", 1)[0] + ".jpg"
    field.save(name, ContentFile(buf.getvalue()), save=False)


def unique_slug(instance, value, max_length=200):
    base = slugify(value)[:max_length] or "item"
    slug, n = base, 2
    model = type(instance)
    while model.objects.filter(slug=slug).exclude(pk=instance.pk).exists():
        suffix = f"-{n}"
        slug = f"{base[: max_length - len(suffix)]}{suffix}"
        n += 1
    return slug


class TamilMixin:
    """Shows the Tamil name/description when the customer has chosen Tamil and one is filled in."""

    def _local(self, field):
        if get_language() == "ta":
            return getattr(self, f"{field}_ta", "") or getattr(self, field)
        return getattr(self, field)

    @property
    def local_name(self):
        return self._local("name")

    @property
    def local_description(self):
        return self._local("description")


class Category(TamilMixin, models.Model):
    name = models.CharField(max_length=100, unique=True)
    name_ta = models.CharField("name in Tamil", max_length=100, blank=True,
                               help_text="Shown to customers who choose தமிழ். Leave empty to show the English name.")
    slug = models.SlugField(max_length=100, unique=True, blank=True,
                            help_text="Web address part. Leave empty to create it from the name.")
    description = models.CharField(max_length=255, blank=True)
    description_ta = models.CharField("description in Tamil", max_length=255, blank=True)
    icon = models.CharField(max_length=8, blank=True, help_text="Optional emoji, e.g. 🥕")
    image = models.ImageField(upload_to="categories/", blank=True)
    display_order = models.PositiveIntegerField(default=0, help_text="Lower numbers are shown first.")
    is_active = models.BooleanField("show on website", default=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name, 100)
        shrink_image(self.image)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("catalog:category", args=[self.slug])


class ProductQuerySet(models.QuerySet):
    def visible(self):
        """Products customers may see: active, in an active category."""
        return self.filter(is_active=True, category__is_active=True).select_related("category")


class Product(TamilMixin, models.Model):
    class Unit(models.TextChoices):
        KG = "kg", pgettext_lazy("unit", "kg")
        GRAM = "g", pgettext_lazy("unit", "g")
        LITRE = "L", pgettext_lazy("unit", "litre")
        ML = "ml", pgettext_lazy("unit", "ml")
        PIECE = "pc", pgettext_lazy("unit", "piece")
        PACKET = "pkt", pgettext_lazy("unit", "packet")
        DOZEN = "dozen", pgettext_lazy("unit", "dozen")
        BUNDLE = "bundle", pgettext_lazy("unit", "bundle")

    MANY = {"pc": pgettext_lazy("unit", "pieces"), "pkt": pgettext_lazy("unit", "packets"),
            "bundle": pgettext_lazy("unit", "bundles")}

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    name = models.CharField(max_length=200)
    name_ta = models.CharField("name in Tamil", max_length=200, blank=True,
                               help_text="Shown to customers who choose தமிழ், e.g. தக்காளி. Leave empty to show the English name.")
    slug = models.SlugField(max_length=200, unique=True, blank=True,
                            help_text="Web address part. Leave empty to create it from the name.")
    brand = models.CharField(max_length=100, blank=True)
    pack_of = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="other_packs",
                                verbose_name="another size of",
                                help_text="For a second size of the same item, e.g. the 5 kg pack of Ponni Rice. "
                                          "Customers see one card and choose the size.")
    description = models.TextField(blank=True)
    description_ta = models.TextField("description in Tamil", blank=True)
    image = models.ImageField(upload_to="products/", blank=True)

    unit_size = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1"),
                                    validators=[MinValueValidator(Decimal("0.01"))],
                                    help_text="How much one unit is, e.g. 1 (kg), 500 (g), 1 (packet).")
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.KG)
    price = models.DecimalField("selling price (₹)", max_digits=10, decimal_places=2,
                                validators=[MinValueValidator(Decimal("0"))],
                                help_text="Price for one unit, including GST.")
    mrp = models.DecimalField("MRP (₹)", max_digits=10, decimal_places=2, null=True, blank=True,
                              validators=[MinValueValidator(Decimal("0"))],
                              help_text="Optional. If higher than the selling price, a discount is shown.")
    gst_rate = models.DecimalField("GST %", max_digits=4, decimal_places=2, default=Decimal("0"),
                                   validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
                                   help_text="GST included in the price. 0 for fresh vegetables and fruits.")
    hsn_code = models.CharField("HSN code", max_length=8, blank=True,
                                validators=[RegexValidator(r"^(\d{4}|\d{6}|\d{8})$", "An HSN code has 4, 6 or 8 digits.")],
                                help_text="Printed on GST bills. Ask your accountant if you're not sure.")

    stock = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"),
                                validators=[MinValueValidator(Decimal("0"))],
                                help_text="Units available to sell.")
    is_available = models.BooleanField("in stock", default=True,
                                       help_text="Untick to show the product as 'Out of stock' at any time.")
    is_active = models.BooleanField("show on website", default=True)
    is_featured = models.BooleanField("featured on home page", default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["is_active", "category"])]
        permissions = [("change_stock", "Can change stock only (Stock page)")]

    def __str__(self):
        return f"{self.name} ({self.unit_label})"

    def save(self, *args, **kwargs):
        if self.pack_of_id:  # always point to the main size, never to another size or to itself
            main = self.pack_of.pack_of_id or self.pack_of_id
            self.pack_of_id = None if main == self.pk else main
        if not self.slug:
            self.slug = unique_slug(self, f"{self.name} {self.unit_label}" if self.pack_of_id else self.name)
        shrink_image(self.image)
        super().save(*args, **kwargs)
        if self.pack_of_id:  # this one had sizes of its own: they move along
            Product.objects.filter(pack_of=self.pk).update(pack_of=self.pack_of_id)

    @property
    def item_id(self):
        """The same number for all sizes of one item."""
        return self.pack_of_id or self.pk

    @property
    def brand_line(self):
        """The brand, unless the name already says it (Aachi Sambar Powder)."""
        return "" if self.brand.lower() in self.name.lower() else self.brand

    def get_absolute_url(self):
        return reverse("catalog:product", args=[self.slug])

    @property
    def unit_label(self):
        size = self.unit_size.normalize() if self.unit_size is not None else 1
        size = f"{size:f}"
        return f"{size} {self.MANY.get(self.unit, self.get_unit_display()) if size != '1' else self.get_unit_display()}"

    @property
    def in_stock(self):
        return self.is_available and self.stock > 0

    FRESH_CATEGORIES = {"vegetables", "fruits"}
    LOW_STOCK = 5

    @property
    def is_fresh(self):
        """Vegetables and fruits get a 'Fresh' tag on the shop."""
        return self.category.slug in self.FRESH_CATEGORIES

    @property
    def low_stock(self):
        """Few left: shown as 'Only N left' so customers know to hurry."""
        return self.in_stock and self.stock <= self.LOW_STOCK

    @property
    def stock_left(self):
        return int(self.stock)

    @property
    def savings(self):
        return (self.mrp - self.price) if self.discount_percent else 0

    @property
    def discount_percent(self):
        if self.mrp and self.price is not None and self.mrp > self.price:
            return int(round((self.mrp - self.price) / self.mrp * 100))
        return 0


@receiver(pre_delete, sender=Product)
def remember_packs(sender, instance, **kwargs):
    instance._packs_left = list(Product.objects.filter(pack_of=instance.pk).order_by("pk").values_list("pk", flat=True))


@receiver(post_delete, sender=Product)
def keep_packs_together(sender, instance, **kwargs):
    """When the main size is deleted, the next size becomes the main one."""
    left = list(Product.objects.filter(pk__in=getattr(instance, "_packs_left", [])).order_by("pk").values_list("pk", flat=True))
    if len(left) > 1:
        Product.objects.filter(pk__in=left[1:]).update(pack_of=left[0])
