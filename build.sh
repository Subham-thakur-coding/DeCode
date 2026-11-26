#!/usr/bin/env bash
set -Eeuo pipefail

echo "=== DeCode production build ==="

echo "=== Installing dependencies ==="
python -m pip install --disable-pip-version-check -r requirements.txt

echo "=== Verifying production security ==="
python deployment/verify_production_security.py

echo "=== Collecting production static files ==="
python manage.py collectstatic --noinput

echo "=== Applying production database migrations ==="
python manage.py migrate --noinput

echo "=== Checking Superadmin provisioning ==="

if [[ "${DECODE_SUPERADMIN_PROVISION:-}" == "CREATE_VERIFIED_SUPERADMIN" ]]; then
    echo "=== Running authorized Superadmin provisioning ==="
    python manage.py provision_production_superadmin
else
    echo "Superadmin provisioning is disabled."
fi

echo "=== DeCode production build completed ==="
