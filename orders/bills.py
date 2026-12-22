"""Bill and bag-label PDFs (A4).

  bill_pdf(orders)   one bill per page, in the active language (English or Tamil)
  label_pdf(orders)  bag labels, 8 to a sheet, with dashed lines to cut along (English, for shop staff)

With a GST number in Store settings the bill is a numbered GST bill (orders.models.Bill) with CGST and SGST.
Without one it is a simple bill with no tax details.
"""
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.utils import dateformat, timezone
from django.utils.translation import get_language, gettext as _, override
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from .gst import split_tax
from .models import Bill, Order, StoreSettings

FONTS = settings.BASE_DIR / "orders" / "fonts"
LOGO = settings.BASE_DIR / "static" / "img" / "logo-mark.svg"
GREEN, INK, MUTED, LINE, TINT = (21, 101, 58), (28, 25, 23), (105, 100, 96), (214, 211, 209), (240, 249, 243)
ZERO = Decimal("0")


def inr(value, sign=True):
    """1573 -> ₹1,573.00, with Indian grouping (1,00,000.00)."""
    whole, paise = f"{abs(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if value < 0 else ''}{'₹' if sign else ''}{tail}.{paise}"


def percent(rate):
    return f"{rate.normalize():f}%"


def street(order):
    """The address without the customer's name, which is printed above it."""
    return order.address.removeprefix(f"{order.customer_name}, ")


class Pdf(FPDF):
    def __init__(self):
        super().__init__(format="A4")
        self.add_font("Noto", "", FONTS / "NotoSansTamil-Regular.ttf")
        self.add_font("Noto", "B", FONTS / "NotoSansTamil-Bold.ttf")
        self.set_text_shaping(True)  # joins Tamil letters correctly
        self.set_auto_page_break(False)
        self.set_margin(0)
        self.c_margin = 0

    def font(self, size, bold=False, color=INK):
        self.set_font("Noto", "B" if bold else "", size)
        self.set_text_color(*color)

    def lines(self, text, w):
        """The text wrapped to width w, as a list of lines."""
        return self.multi_cell(w, 5, text, align="L", dry_run=True, output="LINES") if text else []

    def write_at(self, x, y, text, w=0, h=5, align="L"):
        self.set_xy(x, y)
        self.cell(w or self.get_string_width(text) + 1, h, text, align=align, new_x=XPos.RIGHT, new_y=YPos.TOP)

    def block(self, x, y, w, text, h=5, max_lines=None):
        """Wrapped text. Returns the y just below it."""
        lines = self.lines(text, w)
        if max_lines and len(lines) > max_lines:
            last = lines[max_lines - 1].rstrip()
            while last and self.get_string_width(last + "…") > w:
                last = last[:-1]
            lines = lines[:max_lines - 1] + [last + "…"]
        for line in lines:
            self.write_at(x, y, line.strip(), w, h)
            y += h
        return y

    def fit(self, text, w, size, smallest, bold=False, color=INK):
        """Pick the largest font size (from `size` down) at which the text fits in one line."""
        while size > smallest:
            self.font(size, bold, color)
            if self.get_string_width(text) <= w:
                return
            size -= 0.5
        self.font(smallest, bold, color)


# ---------------------------------------------------------------- bill
def bill_data(order):
    """Everything printed on the bill, with the tax worked out."""
    bill = Bill.issue(order) if order.bill_ready else Bill.objects.filter(order=order).first()
    tamil = get_language() == "ta"
    rows, groups = [], defaultdict(lambda: [ZERO, ZERO, ZERO])
    for item in order.items.select_related("product"):
        rows.append({"name": item.local_name if tamil else item.name, "unit": item.local_unit if tamil else item.unit_label,
                     "hsn": item.hsn_code, "qty": item.quantity, "price": item.price,
                     "rate": item.gst_rate, "total": item.line_total})
    goods = list(rows)
    if order.delivery_fee:
        rows.append({"name": _("Delivery fee"), "unit": "", "hsn": bill.delivery_sac if bill else "", "qty": 1,
                     "price": order.delivery_fee, "rate": bill.delivery_gst_rate if bill else ZERO,
                     "total": order.delivery_fee})
    for r in rows:
        r["taxable"], r["cgst"], r["sgst"] = split_tax(r["total"], r["rate"])
        g = groups[r["rate"]]
        g[0], g[1], g[2] = g[0] + r["taxable"], g[1] + r["cgst"], g[2] + r["sgst"]
    taxed, exempt = any(r["rate"] for r in rows), any(not r["rate"] for r in goods)
    # GST names the document by what was sold: taxed goods, untaxed goods (fresh vegetables), or both
    if not bill:
        title, english = _("Bill"), "Bill"
    elif taxed and exempt:
        title, english = _("Invoice-cum-Bill of Supply"), "Invoice-cum-Bill of Supply"
    elif taxed:
        title, english = _("Tax Invoice"), "Tax Invoice"
    else:
        title, english = _("Bill of Supply"), "Bill of Supply"
    return {"bill": bill, "rows": rows, "groups": sorted(groups.items()), "title": title, "title_en": english,
            "taxable": sum((r["taxable"] for r in rows), ZERO), "cgst": sum((r["cgst"] for r in rows), ZERO),
            "sgst": sum((r["sgst"] for r in rows), ZERO), "total": sum((r["total"] for r in rows), ZERO)}


L, R, W = 14, 196, 182  # left edge, right edge, width (mm)


def _columns(gst):
    """(key, heading, width, align)"""
    if gst:
        return [("n", "#", 7, "L"), ("item", _("Item"), 47, "L"), ("hsn", "HSN", 14, "L"), ("qty", _("Qty"), 14, "R"),
                ("price", _("Price"), 19, "R"), ("taxable", _("Taxable value"), 21, "R"), ("rate", "GST", 11, "R"),
                ("cgst", "CGST", 14, "R"), ("sgst", "SGST", 14, "R"), ("total", _("Amount"), 21, "R")]
    return [("n", "#", 9, "L"), ("item", _("Item"), 97, "L"), ("qty", _("Qty"), 16, "R"), ("price", _("Price"), 28, "R"),
            ("total", _("Amount"), 32, "R")]


def _table_head(pdf, y, cols):
    pdf.font(8, True, GREEN)
    wrapped = [pdf.lines(head, w) for k, head, w, a in cols]
    h = 4 * max(len(x) for x in wrapped) + 3
    pdf.set_fill_color(*TINT)
    pdf.rect(L - 2, y, W + 4, h, "F")
    x = L
    for (k, head, w, a), lines in zip(cols, wrapped):
        for i, line in enumerate(lines):
            pdf.write_at(x, y + 1.5 + 4 * i, line.strip(), w, 4, a)
        x += w
    return y + h + 1.5


def _draw_bill(pdf, order):
    d = bill_data(order)
    bill = d["bill"]
    store = StoreSettings.get()
    seller = bill.seller_name if bill else store.legal_name or settings.STORE_NAME
    address = bill.seller_address if bill else store.bill_address or settings.STORE_ADDRESS
    phone = bill.seller_phone if bill else store.bill_phone or settings.STORE_PHONE
    pdf.add_page()

    # Shop on the left, document name and numbers on the right
    pdf.image(LOGO, L, 13, 15)
    pdf.font(15, True)
    y = pdf.block(L + 19, 12.5, 84, seller, 7)
    pdf.font(8.5, color=MUTED)
    y = pdf.block(L + 19, y, 84, " ".join(address.split()), 4.3)
    if phone:
        y = pdf.block(L + 19, y, 84, _("Phone: %(phone)s") % {"phone": phone}, 4.3)
    if bill:
        pdf.font(9, True)
        y = pdf.block(L + 19, y + 0.5, 84, f"GSTIN: {bill.gstin}", 4.5)
    pdf.font(14, True, GREEN)
    ry = 12.5
    for line in pdf.lines(d["title"], 72):
        pdf.write_at(R - 72, ry, line.strip(), 72, 7, "R")
        ry += 7
    if d["title"] != d["title_en"]:
        pdf.font(8, color=MUTED)
        pdf.write_at(R - 72, ry, d["title_en"], 72, 4, "R")
        ry += 5
    day = timezone.localtime(bill.issued_at if bill else order.created_at)
    facts = [(_("Order"), f"#{order.number}"), (_("Date"), dateformat.format(day, "j M Y"))]
    if bill:
        facts.insert(0, (_("Bill number"), bill.number))
    for label, value in facts:
        pdf.font(9, True)
        pdf.write_at(R - 34, ry, value, 34, 5, "R")
        pdf.font(9, color=MUTED)
        pdf.write_at(R - 76, ry, label, 41, 5, "R")
        ry += 5
    y = max(y, ry) + 4
    pdf.set_draw_color(*LINE)
    pdf.line(L, y, R, y)
    y += 4

    # Customer and delivery
    half = W / 2 - 4
    pdf.font(8, True, GREEN)
    pdf.write_at(L, y, _("Bill to"))
    pdf.write_at(L + half + 8, y, order.get_fulfilment_display())
    pdf.font(10, True)
    ly = pdf.block(L, y + 5, half, order.customer_name, 5)
    at = timezone.localtime(order.scheduled_for)
    ry = pdf.block(L + half + 8, y + 5, half, dateformat.format(at, "D, j M Y, g:i A"), 5)
    pdf.font(9, color=MUTED)
    ly = pdf.block(L, ly, half, order.customer_phone, 4.5)
    ly = pdf.block(L, ly, half, street(order), 4.5)
    ry = pdf.block(L + half + 8, ry, half, f"{order.get_payment_method_display()} · {order.get_payment_status_display()}", 4.5)
    if bill:
        ry = pdf.block(L + half + 8, ry, half, _("Place of supply: %(state)s") % {"state": bill.state}, 4.5)
    y = max(ly, ry) + 5

    # Items
    cols = _columns(bool(bill))
    printed = d["rows"] if bill or not order.delivery_fee else d["rows"][:-1]  # simple bill: the fee is in the totals
    y = _table_head(pdf, y, cols)
    for n, r in enumerate(printed, 1):
        item_w = next(w for k, h, w, a in cols if k == "item") - 2
        pdf.font(9)
        names = pdf.lines(r["name"], item_w)
        height = 4.6 * len(names) + (4 if r["unit"] else 0) + 2.4
        if y + height > 278:
            pdf.add_page()
            pdf.font(9, color=MUTED)
            pdf.write_at(L, 12, _("Order #%(number)s, continued") % {"number": order.number})
            y = _table_head(pdf, 20, cols)
        cells = {"n": str(n), "hsn": r["hsn"] or "-", "qty": str(r["qty"]), "price": inr(r["price"], False),
                 "taxable": inr(r["taxable"], False), "rate": percent(r["rate"]), "cgst": inr(r["cgst"], False),
                 "sgst": inr(r["sgst"], False), "total": inr(r["total"], False)}
        x = L
        for key, head, w, align in cols:
            if key == "item":
                pdf.font(9)
                below = pdf.block(x, y, item_w, r["name"], 4.6)
                pdf.font(7.5, color=MUTED)
                pdf.block(x, below, item_w, r["unit"], 4)
            else:
                pdf.font(8.5, key == "total")
                pdf.write_at(x, y, cells[key], w, 4.6, align)
            x += w
        y += height
        pdf.line(L, y - 1.2, R, y - 1.2)

    # Totals on the right, GST summary on the left
    needed = 58 + 5 * len(d["groups"])
    if y + needed > 284:
        pdf.add_page()
        y = 16
    y += 3
    if bill:
        pdf.font(8, True, GREEN)
        pdf.write_at(L, y, _("GST summary"))
        widths, sy = (18, 26, 20, 20), y + 6
        for cells, bold in [(("GST", _("Taxable value"), "CGST", "SGST"), True)] + [
                ((percent(rate), *(inr(v, False) for v in g)), False) for rate, g in d["groups"]]:
            x = L
            for i, (text, w) in enumerate(zip(cells, widths)):
                pdf.fit(text, w, 8, 6, bold, MUTED if bold else INK)
                pdf.write_at(x, sy, text, w, 4.5, "R" if i else "L")
                x += w
            sy += 5
    tx, ty = R - 82, y
    rows = [(_("Taxable value"), d["taxable"]), ("CGST", d["cgst"]), ("SGST", d["sgst"])] if bill else [
        (_("Item total"), order.subtotal), (_("Delivery fee"), order.delivery_fee)]
    for label, value in rows:
        pdf.font(9, color=MUTED)
        pdf.write_at(tx, ty, label, 50, 5)
        pdf.font(9)
        pdf.write_at(R - 32, ty, _("FREE") if not bill and label == _("Delivery fee") and not value else inr(value), 32, 5, "R")
        ty += 5.5
    pdf.set_fill_color(*GREEN)
    pdf.rect(tx - 3, ty + 1, R + 3 - tx + 3, 10, "F", round_corners=True, corner_radius=2)
    white = (255, 255, 255)
    pdf.font(11, True, white)
    pdf.write_at(tx, ty + 1, _("Total"), 40, 10)
    pdf.font(13, True, white)
    pdf.write_at(R - 42, ty + 1, inr(d["total"]), 42, 10, "R")
    ty += 14
    if order.status != Order.Status.CANCELLED:
        paid = order.payment_status == Order.PaymentStatus.PAID
        pdf.font(9, True, GREEN if paid else INK)
        pdf.write_at(tx, ty, order.get_payment_status_display(), R - tx, 5, "R")

    # Foot of the bill
    fy = max(ty + 10, 258)
    if bill:
        pdf.font(8, color=MUTED)
        pdf.write_at(R - 70, fy - 6, _("For %(shop)s") % {"shop": seller}, 70, 5, "R")
        pdf.write_at(R - 70, fy + 8, _("Authorised signature"), 70, 5, "R")
    pdf.font(8, color=MUTED)
    notes = [_("Thank you for shopping with us!")]
    if bill:
        notes = [_("All prices include GST."), _("Tax payable on reverse charge: No")] + notes
    for note in notes:
        fy = pdf.block(L, fy, 100, note, 4.5)

    if order.status == Order.Status.CANCELLED:
        pdf.font(60, True, (220, 38, 38))
        with pdf.local_context(fill_opacity=0.18), pdf.rotation(35, 105, 148):
            pdf.write_at(0, 138, _("CANCELLED"), 210, 20, "C")


def pdf_response(content, filename):
    """Send a PDF as a download. Bills hold personal details, so browsers must not cache them."""
    from django.http import HttpResponse
    response = HttpResponse(content, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    return response


def bill_pdf(orders):
    pdf = Pdf()
    for order in orders:
        _draw_bill(pdf, order)
    pdf.set_title(", ".join(o.number for o in orders)[:200])
    return bytes(pdf.output())


# ---------------------------------------------------------------- bag labels
COLS, ROWS = 2, 4
CELL_W, CELL_H = 210 / COLS, 297 / ROWS


def _draw_label(pdf, order, x, y):
    pad = 7
    x, y, w, bottom = x + pad, y + pad - 1, CELL_W - 2 * pad, y + CELL_H - pad
    pickup = order.fulfilment == Order.Fulfilment.PICKUP
    pdf.font(8, color=MUTED)
    pdf.write_at(x, y, settings.STORE_NAME)
    pdf.font(11, True)
    pdf.write_at(x + w - 60, y, f"#{order.number}", 60, 5, "R")
    at = timezone.localtime(order.scheduled_for)
    pdf.set_fill_color(*INK)
    pdf.rect(x, y + 6.5, w, 7.5, "F", round_corners=True, corner_radius=1.5)
    pdf.font(10, True, (255, 255, 255))
    pdf.write_at(x + 3, y + 6.5, "PICKUP" if pickup else "DELIVERY", 30, 7.5)
    pdf.write_at(x + w - 63, y + 6.5, dateformat.format(at, "D j M, g:i A"), 60, 7.5, "R")

    ty = y + 16
    pdf.fit(order.customer_name, w, 14, 9, True)
    ty = pdf.block(x, ty, w, order.customer_name, 6.5, max_lines=1)
    pdf.font(11, True)
    ty = pdf.block(x, ty, w, order.customer_phone, 5.5)
    if not pickup:
        pdf.font(9)
        ty = pdf.block(x, ty + 0.5, w, street(order), 4.4, max_lines=3 if order.notes else 4)
    if order.notes:
        pdf.font(8, color=MUTED)
        pdf.block(x, ty + 0.5, w, f"Note: {order.notes}", 4, max_lines=1)

    pdf.set_draw_color(*LINE)
    pdf.line(x, bottom - 9, x + w, bottom - 9)
    n = order.item_count
    pdf.font(9, color=MUTED)
    pdf.write_at(x, bottom - 7.5, f"{n} item{'' if n == 1 else 's'}", 25, 8)
    paid = order.payment_status == Order.PaymentStatus.PAID
    pdf.font(14, True)
    pdf.write_at(x + w - 66, bottom - 7.5, "PAID" if paid else f"COLLECT {inr(order.total)}", 66, 8, "R")


def label_pdf(orders):
    pdf = Pdf()
    with override("en"):
        for i, order in enumerate(orders):
            spot = i % (COLS * ROWS)
            if spot == 0:
                pdf.add_page()
                pdf.set_draw_color(*LINE)
                pdf.set_dash_pattern(dash=2, gap=2)
                pdf.line(CELL_W, 0, CELL_W, 297)
                for r in range(1, ROWS):
                    pdf.line(0, r * CELL_H, 210, r * CELL_H)
                pdf.set_dash_pattern()
            _draw_label(pdf, order, (spot % COLS) * CELL_W, (spot // COLS) * CELL_H)
    pdf.set_title("Bag labels")
    return bytes(pdf.output())
