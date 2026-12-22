"""Session-based shopping cart: {product_id: quantity}. No extra tables, works for guests too."""
from dataclasses import dataclass
from decimal import Decimal

from catalog.models import Product

SESSION_KEY = "cart"
MAX_QTY = 20


@dataclass
class Line:
    product: Product
    quantity: int

    @property
    def total(self):
        return self.product.price * self.quantity

    @property
    def max_quantity(self):
        return max_allowed(self.product)


def max_allowed(product):
    if not product.in_stock:
        return 0
    return max(0, min(MAX_QTY, int(product.stock)))


class Cart:
    def __init__(self, request):
        self.session = request.session
        raw = self.session.get(SESSION_KEY) or {}
        self.data = {str(k): int(v) for k, v in raw.items() if str(v).isdigit() and int(v) > 0}
        self._lines = None

    # ---- reading ----
    def quantity(self, product_id):
        return self.data.get(str(product_id), 0)

    @property
    def count(self):
        return sum(self.data.values())

    def __len__(self):
        return len(self.data)

    def lines(self):
        """Cart lines for products that still exist and are visible (others are dropped)."""
        if self._lines is None:
            products = Product.objects.visible().select_related("category").in_bulk(
                [int(k) for k in self.data if k.isdigit()])
            lines = [Line(products[int(k)], q) for k, q in self.data.items()
                     if k.isdigit() and int(k) in products]
            if len(lines) != len(self.data):
                self.data = {str(l.product.pk): l.quantity for l in lines}
                self._save()  # (this clears the cache, so set it afterwards)
            self._lines = lines
        return self._lines

    @property
    def subtotal(self):
        return sum((l.total for l in self.lines()), Decimal("0"))

    # ---- changing ----
    def set(self, product, quantity):
        """Set a quantity, limited to what is in stock. Returns the quantity actually set."""
        quantity = max(0, min(int(quantity), max_allowed(product)))
        if quantity:
            self.data[str(product.pk)] = quantity
        else:
            self.data.pop(str(product.pk), None)
        self._save()
        return quantity

    def add(self, product, delta=1):
        return self.set(product, self.quantity(product.pk) + delta)

    def clear(self):
        self.data = {}
        self._save()

    def _save(self):
        self._lines = None
        self.session[SESSION_KEY] = self.data
        self.session.modified = True


@dataclass
class Bill:
    subtotal: Decimal
    delivery_fee: Decimal
    min_order: Decimal
    free_delivery_above: Decimal

    @property
    def total(self):
        return self.subtotal + self.delivery_fee

    @property
    def below_minimum(self):
        return self.subtotal < self.min_order

    @property
    def short_of_minimum(self):
        return max(Decimal("0"), self.min_order - self.subtotal)

    @property
    def short_of_free_delivery(self):
        return max(Decimal("0"), self.free_delivery_above - self.subtotal)

    @property
    def free_delivery_progress(self):
        if not self.free_delivery_above:
            return 100
        return min(100, int(self.subtotal / self.free_delivery_above * 100))


def make_bill(subtotal, settings, fulfilment="delivery"):
    fee = settings.delivery_fee(subtotal) if fulfilment == "delivery" else Decimal("0")
    return Bill(subtotal, fee, settings.min_order_value, settings.free_delivery_above)
