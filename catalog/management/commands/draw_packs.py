"""Draw a plain pack with the product's name for products that have no photo of their own.

Usage:  python manage.py draw_packs          (only the missing ones)
        python manage.py draw_packs --all    (draw all again)

The pictures go to catalog/pack_images and are used by seed_catalog. They are our own drawings, not the
brand's artwork: replace them with your own photos of the packs when you have time.
"""
from colorsys import hls_to_rgb
from zlib import crc32

from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .seed_catalog import LISTS, PACKS, PHOTOS, read_list

FONTS = ["seguibl.ttf", "seguisb.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]  # the first one this computer has
SIDE, ZOOM = 640, 2
HUES = [4, 22, 38, 92, 140, 168, 192, 210, 228, 262, 296, 332, 350]


def font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size * ZOOM)
        except OSError:
            pass
    raise CommandError("No font found to write the names with.")


def colour(hue, light, strength):
    return tuple(round(x * 255) for x in hls_to_rgb(hue / 360, light, strength))


def wrapped(draw, text, width, biggest, smallest=26, lines=4):
    """The largest font with which the name fits, and its lines."""
    for size in range(biggest, smallest - 1, -2):
        f, rows = font(size), [""]
        for word in text.split():
            longer = f"{rows[-1]} {word}".strip()
            if draw.textlength(longer, f) <= width * ZOOM:
                rows[-1] = longer
            else:
                rows.append(word)
        if len(rows) <= lines and all(draw.textlength(r, f) <= width * ZOOM for r in rows):
            break
    return f, rows, size


def draw_pack(name, brand, shape):
    hue = HUES[crc32((brand or name).encode()) % len(HUES)]
    main, dark, pale = colour(hue, .46, .62), colour(hue, .33, .62), colour(hue, .94, .55)
    img = Image.new("RGB", (SIDE * ZOOM, SIDE * ZOOM), pale)
    box = lambda *xy: [round(v * ZOOM) for v in xy]  # noqa: E731

    shadow = Image.new("L", img.size, 0)
    floor = 428 if shape == "bar" else 548
    ImageDraw.Draw(shadow).ellipse(box(130, floor, 510, floor + 50), fill=85)
    img.paste(dark, mask=shadow.filter(ImageFilter.GaussianBlur(16 * ZOOM)))
    d = ImageDraw.Draw(img)

    def rect(x0, y0, x1, y1, fill, r=0, **kw):
        d.rounded_rectangle(box(x0, y0, x1, y1), r * ZOOM, fill=fill, **kw)

    if shape in ("pouch", "bag", "sack"):
        x0, x1 = (150, 490) if shape == "pouch" else (140, 500)
        rect(x0, 70, x1, 575, main, 22 if shape == "pouch" else 34)
        if shape == "pouch":   # crimped top and bottom
            rect(x0, 70, x1, 104, dark, 14)
            rect(x0, 546, x1, 575, dark, 14)
            for x in range(x0 + 12, x1 - 6, 13):
                d.line(box(x, 76, x, 98), fill=main, width=2 * ZOOM)
                d.line(box(x, 551, x, 570), fill=main, width=2 * ZOOM)
        else:                  # tied or stitched top
            rect(x0 + 22, 52, x1 - 22, 96, dark, 14)
            for x in range(x0 + 40, x1 - 40, 24):
                d.line(box(x, 74, x + 12, 74), fill=pale, width=4 * ZOOM)
        label = (x0 + 26, 190, x1 - 26, 440)
    elif shape == "box":
        d.polygon(box(118, 130, 158, 88, 538, 88, 498, 130), fill=colour(hue, .62, .6))
        d.polygon(box(498, 130, 538, 88, 538, 528, 498, 572), fill=dark)
        rect(118, 130, 498, 572, main)
        label = (144, 226, 472, 474)
    elif shape == "bar":
        rect(70, 210, 570, 450, main, 18)
        for x0, x1 in ((70, 104), (536, 570)):
            rect(x0, 210, x1, 450, dark, 12)
            for y in range(222, 444, 13):
                d.line(box(x0 + 6, y, x1 - 6, y), fill=main, width=2 * ZOOM)
        label = (124, 244, 516, 416)
    elif shape == "jar":
        rect(176, 72, 464, 138, dark, 14)
        rect(150, 126, 490, 576, main, 46)
        label = (150, 216, 490, 480)
    elif shape == "tin":
        rect(160, 90, 480, 576, main, 20)
        d.ellipse(box(160, 66, 480, 124), fill=dark)
        d.ellipse(box(178, 74, 462, 114), fill=colour(hue, .75, .3))
        label = (160, 206, 480, 470)
    else:  # bottle
        rect(270, 40, 370, 98, dark, 12)
        rect(284, 90, 356, 170, main, 8)
        d.polygon(box(284, 138, 356, 138, 462, 246, 178, 246), fill=main)
        rect(178, 214, 462, 578, main, 34)
        label = (178, 282, 462, 506)

    # a soft line of light on the left, then the label with the name
    light = Image.new("L", img.size, 0)
    reach = 20 if shape == "bar" else 70
    top, bottom = label[1] - reach, label[3] + reach
    ImageDraw.Draw(light).rounded_rectangle(box(label[0] + 10, top, label[0] + 30, bottom), 10 * ZOOM, fill=70)
    img.paste((255, 255, 255), mask=light.filter(ImageFilter.GaussianBlur(5 * ZOOM)))
    full = shape in ("jar", "tin", "bottle")
    rect(*label, (255, 255, 255), 0 if full else 20)

    rest = name
    if brand and name.startswith(brand) and len(name) > len(brand) + 2:
        rest = name[len(brand):].strip()
    heading = brand if rest != name else ""
    width, middle = label[2] - label[0] - 36, (label[0] + label[2]) / 2
    f, rows, size = wrapped(d, rest, width, 50, lines=3 if heading else 4)
    f2, rows2, size2 = wrapped(d, heading, width, 34, 18, 1) if heading else (None, [], 0)
    total = len(rows) * size * 1.14 + (size2 * 1.5 if heading else 0)
    y = (label[1] + label[3]) / 2 - total / 2
    if heading:
        d.text(box(middle, y + size2 * .6), heading, font=f2, fill=main, anchor="mm")
        y += size2 * 1.5
    for row in rows:
        d.text(box(middle, y + size * .57), row, font=f, fill=colour(hue, .2, .5), anchor="mm")
        y += size * 1.14
    return img.resize((SIDE, SIDE), Image.LANCZOS)


class Command(BaseCommand):
    help = "Draw plain packs with the name for products without a photo."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="draw all of them again")
        parser.add_argument("--list", choices=sorted(LISTS), default="sivaram", help="which product list (default: sivaram)")

    def handle(self, *args, **options):
        PACKS.mkdir(exist_ok=True)
        done = 0
        for _cat, items in read_list(LISTS[options["list"]]):
            for item in items:
                target = PACKS / f"{slugify(item.name)}.jpg"
                if (item.photo and (PHOTOS / f"{item.photo}.jpg").exists()) or (target.exists() and not options["all"]):
                    continue
                draw_pack(item.name, item.brand, item.shape).save(target, quality=84, optimize=True)
                done += 1
        self.stdout.write(self.style.SUCCESS(f"{done} pack picture(s) drawn in {PACKS.name}/."))
