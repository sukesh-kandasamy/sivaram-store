from decimal import Decimal

from .cart import Cart


def cart(request):
    c = Cart(request)
    count = c.count
    return {
        "cart_count": count,
        "cart_qty": c.data,  # {"product_id": qty} for Add/stepper buttons
        "cart_subtotal": c.subtotal if count else Decimal("0"),  # one small query, only when the cart has items
    }
