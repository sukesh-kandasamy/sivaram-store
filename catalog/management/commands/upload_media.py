"""Copy the photos in media/ on this PC to Cloudinary, under the exact names the live database uses.

Run it once from your PC with CLOUDINARY_URL set, after the products are in the live database:

    .venv\\Scripts\\python manage.py upload_media

Photos already there are skipped, so it is safe to run again (for example after a network drop).
"""
import time
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from catalog.models import Category, Product


class Command(BaseCommand):
    help = "Upload product and category photos from media/ to Cloudinary."

    def handle(self, *args, **options):
        if not settings.CLOUDINARY_URL:
            raise CommandError("CLOUDINARY_URL is not set, so there is nowhere to upload to.")
        import cloudinary.api
        import cloudinary.uploader
        from cloudinary_storage import app_settings

        prefix = app_settings.PREFIX.strip("/")
        root = Path(settings.MEDIA_ROOT)
        names = {obj.image.name for model in (Product, Category)
                 for obj in model.objects.exclude(image="").only("image")}

        # The site links to "<prefix>/<name>"; Cloudinary reads the extension as the format,
        # so the photo must be stored with that path, minus the extension, as its public id.
        def public_id(name):
            return str(PurePosixPath(prefix, name).with_suffix(""))

        already = self._existing_ids(cloudinary.api, prefix)
        sent = skipped = missing = failed = 0
        for name in sorted(names):
            local = root / name
            if not local.is_file():
                missing += 1
                self.stderr.write(f"Not on this PC: {name}")
                continue
            pid = public_id(name)
            if pid in already:
                skipped += 1
                continue
            try:
                self._retry(cloudinary.uploader.upload, str(local), public_id=pid, overwrite=True,
                            resource_type="image", tags=[app_settings.MEDIA_TAG])
            except Exception as exc:  # network kept failing for this photo; carry on with the rest
                failed += 1
                self.stderr.write(f"Could not upload {name}: {type(exc).__name__}")
                continue
            sent += 1
            if sent % 50 == 0:
                self.stdout.write(f"  {sent} uploaded so far...")
        self.stdout.write(self.style.SUCCESS(
            f"Uploaded {sent}, already there {skipped}, missing on this PC {missing}, failed {failed}."))
        if failed:
            self.stderr.write("Run the command again to retry the failed photos.")

    def _existing_ids(self, api, prefix):
        ids, cursor = set(), None
        while True:
            page = self._retry(api.resources, type="upload", prefix=f"{prefix}/", max_results=500,
                               **({"next_cursor": cursor} if cursor else {}))
            ids.update(r["public_id"] for r in page["resources"])
            cursor = page.get("next_cursor")
            if not cursor:
                return ids

    @staticmethod
    def _retry(func, *args, attempts=5, **kwargs):
        for attempt in range(attempts):
            try:
                return func(*args, **kwargs)
            except Exception:
                if attempt == attempts - 1:
                    raise
                time.sleep(2 * (attempt + 1))
