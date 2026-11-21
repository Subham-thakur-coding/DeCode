
"""
Isolated PostgreSQL settings for DeCode storage-deletion concurrency tests.

Usage:
    python manage.py test \
        workspace.tests.test_storage_deletion_concurrency \
        --settings=config.settings_postgres_concurrency

Safety:
- Uses the dedicated local PostgreSQL test role.
- Does not use the normal development SQLite database.
- Refuses to run without the dedicated test-role password.
- Refuses to use an unexpected database name.
- Restricts the PostgreSQL host to local loopback.
- Uses a dedicated disposable Django test database.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403,F401


EXPECTED_DATABASE = "decode_concurrency_base"
EXPECTED_TEST_DATABASE = "test_decode_concurrency_base"
EXPECTED_USER = "decode_concurrency_tester"

database_password = os.environ.get(
    "DECODE_CONCURRENCY_TEST_DB_PASSWORD",
    "",
)

if not database_password:
    raise ImproperlyConfigured(
        "DECODE_CONCURRENCY_TEST_DB_PASSWORD must be set "
        "before running PostgreSQL concurrency tests."
    )

if os.environ.get("DJANGO_DATABASE_ENGINE", "").strip().lower() not in {
    "postgres",
    "postgresql",
}:
    raise ImproperlyConfigured(
        "Set DJANGO_DATABASE_ENGINE=postgresql for this test."
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": EXPECTED_DATABASE,
        "USER": EXPECTED_USER,
        "PASSWORD": database_password,
        "HOST": "127.0.0.1",
        "PORT": 5432,
        "CONN_MAX_AGE": 0,
        "OPTIONS": {},
        "TEST": {
            "NAME": EXPECTED_TEST_DATABASE,
        },
    }
}
