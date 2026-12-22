"""Copy the photos in media/ on this PC to the photo storage the settings use (Cloudinary on the live site).

Run it once from your PC with CLOUDINARY_URL set, after the products are in the live database:

    .venv\\Scripts\\python manage.py upload_media

Files already uploaded are skipped, so it is safe to run again.
"""
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from catalog.models import Category, Product


class Command(BaseCommand):
    help = "Upload product and category photos from media/ to the configured photo storage."

    def handle(self, *args, **options):
        if not settings.CLOUDINARY_URL:
            raise CommandError("CLOUDINARY_URL is not set, so photos would only be copied onto this PC.")
        root = Path(settings.MEDIA_ROOT)
        names = {obj.image.name for model in (Product, Category)
                 for obj in model.objects.exclude(image="").only("image")}
        sent = skipped = missing = 0
        for name in sorted(names):
            local = root / name
            if not local.is_file():
                missing += 1
                self.stderr.write(f"Not on this PC: {name}")
                continue
            if default_storage.exists(name):
                skipped += 1
                continue
            with local.open("rb") as fh:
                saved = default_storage.save(name, File(fh))
            if saved != name:
                self.stderr.write(f"Stored {name} as {saved}")
            sent += 1
        self.stdout.write(self.style.SUCCESS(
            f"Uploaded {sent}, already there {skipped}, missing on this PC {missing}."))
