#!/usr/bin/env bash
# Render runs this on every deploy (see render.yaml).
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput

# First deploy only: make the owner's admin login from DJANGO_SUPERUSER_* settings on Render.
# Free Render services have no shell, so this replaces "createsuperuser". It does nothing once the login exists.
if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python manage.py createsuperuser --noinput || echo "Admin login already exists, skipped."
fi
