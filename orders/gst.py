"""GST helpers: checking the GST number and splitting tax out of prices that already include it."""
import re
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError

PAISA = Decimal("0.01")
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

# First two digits of a GST number
STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def check_digit(first14):
    """The last character of a GST number, worked out from the first 14."""
    total = 0
    for i, ch in enumerate(first14):
        n = _CHARS.index(ch) * (1 + i % 2)
        total += n // 36 + n % 36
    return _CHARS[-total % 36]


def validate_gstin(value):
    value = value.upper()  # StoreSettings.save() stores it in capitals
    if not _GSTIN.match(value) or value[:2] not in STATES:
        raise ValidationError("A GST number has 15 letters and digits, e.g. 33ABCDE1234F1Z followed by one more.")
    if check_digit(value[:14]) != value[14]:
        raise ValidationError("This GST number has a typing mistake. Please check it against your GST certificate.")


def split_tax(amount, rate):
    """(taxable, cgst, sgst) inside an amount that already includes GST. The three always add up to `amount`."""
    half = (amount * rate / (2 * (100 + rate))).quantize(PAISA, ROUND_HALF_UP)
    return amount - 2 * half, half, half
