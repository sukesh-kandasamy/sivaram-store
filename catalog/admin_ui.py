"""Small helpers for tidy, icon-led cells in the management panel lists."""
from django.utils import timezone
from django.utils.html import format_html

from .templatetags.shop import rupees


def icon_text(icon, text, muted=False):
    """An outline icon followed by text, e.g. a truck + 'Delivery'."""
    return format_html('<span class="cm-cell{}"><span class="material-symbols-outlined">{}</span>{}</span>',
                       " cm-cell-muted" if muted else "", icon, text)


def money(value):
    return format_html('<span class="cm-money">{}</span>', rupees(value))


def when(dt):
    """'Today, 6:30 PM' / 'Tomorrow, 9:00 AM' / 'Mon 14 Dec, 8:15 AM'."""
    if not dt:
        return "—"
    local = timezone.localtime(dt)
    today = timezone.localdate()
    day = ("Today" if local.date() == today else
           "Tomorrow" if (local.date() - today).days == 1 else
           "Yesterday" if (today - local.date()).days == 1 else local.strftime("%a %d %b"))
    return f"{day}, {local.strftime('%I:%M %p').lstrip('0')}"


def initials(name):
    parts = [p for p in (name or "").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"
