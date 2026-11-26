import os
import re

from .settings import *


test_database = os.environ.get(
    "DECODE_PG_TEST_DATABASE", ""
)

if not re.fullmatch(
    r"test_decode_media_[a-f0-9]{32}",
    test_database,
):
    raise RuntimeError(
        "Invalid isolated PostgreSQL test database name."
    )

username = os.environ.get(
    "DECODE_TEST_PG_USER", ""
)

password = os.environ.get(
    "DECODE_TEST_PG_PASSWORD", ""
)

if not username or not password:
    raise RuntimeError(
        "Local PostgreSQL test credentials are required."
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "postgres",
        "USER": username,
        "PASSWORD": password,
        "HOST": "127.0.0.1",
        "PORT": "5432",
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "connect_timeout": 5,
        },
        "TEST": {
            "NAME": test_database,
        },
    }
}

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]
