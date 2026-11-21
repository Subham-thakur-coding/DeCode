#!/usr/bin/env bash
set -Eeuo pipefail

echo "=== DeCode production build ==="

echo "=== Installing dependencies ==="
python -m pip install --disable-pip-version-check -r requirements.txt

echo "=== Collecting production static files ==="
python manage.py collectstatic --noinput

echo "=== Applying production database migrations ==="
python manage.py migrate --noinput

echo "=== DeCode production build completed ==="