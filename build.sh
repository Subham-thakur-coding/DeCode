#!/usr/bin/env bash
set -Eeuo pipefail

echo "=== DeCode production build ==="

python -m pip install --disable-pip-version-check -r requirements.txt

echo "=== Collecting production static files ==="
python manage.py collectstatic --noinput

echo "=== DeCode build completed ==="
