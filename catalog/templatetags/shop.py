from decimal import Decimal, InvalidOperation

from django import template
from django.utils.translation import gettext_lazy

register = template.Library()


@register.filter
def rupees(value):
    """Format a number as Indian rupees: 1234.5 -> ₹1,234.50, 50 -> ₹50."""
    try:
        value = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    whole = int(value)
    paise = abs(value - whole)
    digits = str(abs(whole))
    if len(digits) > 3:  # Indian grouping: 12,34,567
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    sign = "-" if value < 0 else ""
    text = f"{sign}₹{digits}"
    if paise:
        text += f"{paise:.2f}"[1:]
    return text


@register.filter
def qty_in(cart_qty, product_id):
    """Quantity of a product in the cart dict from the cart context processor."""
    try:
        return cart_qty.get(str(product_id), 0)
    except AttributeError:
        return 0


@register.filter
def delivers(pincode, store_settings):
    """True if the shop delivers to this pincode."""
    return store_settings.delivers_to(pincode)


@register.filter
def sub(value, arg):
    """value - arg (for showing savings)."""
    try:
        return Decimal(value) - Decimal(arg)
    except (InvalidOperation, TypeError, ValueError):
        return ""


@register.simple_tag(takes_context=True)
def query_with(context, **kwargs):
    """Current query string with some parameters replaced (used by pagination and sorting)."""
    params = context["request"].GET.copy()
    for key, val in kwargs.items():
        if val in (None, ""):
            params.pop(key, None)
        else:
            params[key] = val
    return params.urlencode()


@register.simple_tag
def asset(path):
    """URL for a CSS/JS file. On a PC (DEBUG) it adds ?v=<last change time> so the browser
    never keeps an old copy; on the live site the hashed file names do the same job."""
    import os
    from django.conf import settings
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static
    url = static(path)
    if settings.DEBUG:
        found = finders.find(path)
        if found:
            url += f"?v={int(os.path.getmtime(found))}"
    return url


FIELD_ICONS = {
    "username": "user", "full_name": "user", "first_name": "user", "phone": "phone", "email": "mail",
    "password": "lock", "password1": "lock", "password2": "lock", "old_password": "lock",
    "new_password1": "lock", "new_password2": "lock", "current_password": "lock",
    "house": "home", "street": "pin", "landmark": "pin", "city": "store", "pincode": "pin",
}


@register.filter
def field_icon(field):
    """Outline icon name shown inside a form input, based on the field's name."""
    if isinstance(field, str):  # an icon name was given directly
        return field
    return FIELD_ICONS.get(getattr(field, "name", ""), "")


@register.filter
def split(value, sep=","):
    return value.split(sep)


@register.filter
def is_in(value, container):
    """value in a list, or in a comma-separated string like "a,b,c" (whole items only)."""
    if isinstance(container, str):
        container = container.split(",")
    return value in container


PASSWORD_RULES = [
    ("length", gettext_lazy("Be at least 8 characters long")),
    ("numeric", gettext_lazy("Not be only numbers")),
    ("common", gettext_lazy("Not be a common password (like password123)")),
    ("personal", gettext_lazy("Not be too similar to your name, mobile number or email")),
]


@register.simple_tag
def password_rules():
    return PASSWORD_RULES
