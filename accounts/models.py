import re

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _, pgettext_lazy

phone_validator = RegexValidator(r"^[6-9]\d{9}$", _("Enter a valid 10-digit mobile number."))
pincode_validator = RegexValidator(r"^\d{6}$", _("Enter a valid 6-digit pincode."))


def normalize_phone(value):
    """'+91 98765 43210' / '098765-43210' -> '9876543210'. Returns '' if it doesn't look like a phone."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField("mobile number", max_length=10, unique=True, validators=[phone_validator])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "customer"
        verbose_name_plural = "customers"

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} ({self.phone})"


class Address(models.Model):
    class Label(models.TextChoices):
        HOME = "home", pgettext_lazy("address label", "Home")
        WORK = "work", pgettext_lazy("address label", "Work")
        OTHER = "other", pgettext_lazy("address label", "Other")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=10, choices=Label.choices, default=Label.HOME)
    full_name = models.CharField(_("receiver's name"), max_length=100)
    phone = models.CharField(_("receiver's mobile"), max_length=10, validators=[phone_validator])
    house = models.CharField(_("house / flat no., building"), max_length=150)
    street = models.CharField(_("street, area"), max_length=200)
    landmark = models.CharField(max_length=150, blank=True)
    city = models.CharField(max_length=80)
    pincode = models.CharField(max_length=6, validators=[pincode_validator])
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "-created_at"]
        verbose_name_plural = "addresses"

    def __str__(self):
        return f"{self.get_label_display()}: {self.one_line}"

    @property
    def one_line(self):
        parts = [self.house, self.street, self.landmark, f"{self.city} - {self.pincode}"]
        return ", ".join(p for p in parts if p)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            others = Address.objects.filter(user=self.user).exclude(pk=self.pk)
            if not others.exists():
                self.is_default = True
            elif self.is_default:
                others.update(is_default=False)
            super().save(*args, **kwargs)
