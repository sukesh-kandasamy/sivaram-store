"""Django's own password messages, listed here so `manage.py translations` picks them up.

Django has no Tamil for these (nor for day/month names); our translation file supplies it. Never imported, only read.
The text must match Django's exactly (including the curly ’).
"""
from django.utils.translation import gettext_lazy as _, ngettext_lazy

TEXTS = [
    ngettext_lazy("This password is too short. It must contain at least %d character.",
                  "This password is too short. It must contain at least %d characters.", 8),
    ngettext_lazy("Your password must contain at least %(min_length)d character.",
                  "Your password must contain at least %(min_length)d characters.", 8),
    _("The password is too similar to the %(verbose_name)s."),
    _("Your password can’t be too similar to your other personal information."),
    _("This password is too common."),
    _("Your password can’t be a commonly used password."),
    _("This password is entirely numeric."),
    _("Your password can’t be entirely numeric."),
]

# Day and month names used by the date filter ("D", "l", "M") on order and checkout pages.
TEXTS += [
    _("Monday"), _("Mon"),
    _("Tuesday"), _("Tue"),
    _("Wednesday"), _("Wed"),
    _("Thursday"), _("Thu"),
    _("Friday"), _("Fri"),
    _("Saturday"), _("Sat"),
    _("Sunday"), _("Sun"),
    _("jan"),
    _("feb"),
    _("mar"),
    _("apr"),
    _("may"),
    _("jun"),
    _("jul"),
    _("aug"),
    _("sep"),
    _("oct"),
    _("nov"),
    _("dec"),
]
