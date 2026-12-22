"""Pack sizes. Each size (1 kg, 5 kg ...) is its own Product with its own price and stock, so the cart,
orders, bills and stock work on it directly. Sizes of one item point to its main product with `pack_of`;
the shop shows them as one card with a size picker."""
from django.db.models import BigIntegerField, Case, Count, Exists, ExpressionWrapper, F, OuterRef, Q, Value, When
from django.db.models.functions import Coalesce

from .models import Product

IN_STOCK = Q(is_available=True, stock__gt=0)
TO_BASE = {"kg": 1000, "g": 1, "L": 1000, "ml": 1}


def one_per_item(queryset):
    """Keep one size of each item: one in stock if possible, then the main one. Use it after all other filters."""
    ranked = queryset.annotate(
        item=Coalesce("pack_of_id", "id", output_field=BigIntegerField()),
        rank=ExpressionWrapper(Case(When(IN_STOCK, then=Value(0)), default=Value(1_000_000_000), output_field=BigIntegerField())
                               + Case(When(pack_of__isnull=True, then=Value(0)), default=F("id"), output_field=BigIntegerField()),
                               output_field=BigIntegerField()))
    better = ranked.filter(item=OuterRef("item"), rank__lt=OuterRef("rank")).order_by()
    return ranked.filter(~Exists(better))


def with_packs(products):
    """Give each product `packs`: all its visible sizes, smallest first (empty when there is only one)."""
    products = list(products)
    items = {p.item_id for p in products}
    groups = {}
    if items:
        for p in Product.objects.visible().filter(Q(pk__in=items) | Q(pack_of__in=items)):
            groups.setdefault(p.item_id, []).append(p)
    for p in products:
        group = groups.get(p.item_id, [])
        p.packs = sorted(group, key=pack_size) if len(group) > 1 else []
    return products


def pack_size(p):
    return (p.unit not in TO_BASE, p.unit_size * TO_BASE.get(p.unit, 1), p.price)


def item_count():
    """Number of items (not sizes) a category shows; for Category.objects.annotate(n=item_count())."""
    return Count(Coalesce("products__pack_of_id", "products__id"), filter=Q(products__is_active=True), distinct=True)
