
"""
DeCode avatar storage configuration.

Provides an explicit environment-controlled switch
for Appwrite-backed avatar storage.

The switch defaults to disabled so existing local
development behavior remains unchanged.
"""

import os

from django.core.exceptions import ImproperlyConfigured


def appwrite_avatar_storage_enabled():
    """
    Return whether Appwrite avatar storage is enabled.

    Accepted true values:
        true, 1, yes, on

    Accepted false values:
        false, 0, no, off

    Defaults to False.
    """
    raw_value = os.getenv(
        "DECODE_USE_APPWRITE_STORAGE",
        "false",
    ).strip().lower()

    if raw_value in {"true", "1", "yes", "on"}:
        return True

    if raw_value in {"false", "0", "no", "off"}:
        return False

    raise ImproperlyConfigured(
        "DECODE_USE_APPWRITE_STORAGE must be "
        "a boolean value."
    )
