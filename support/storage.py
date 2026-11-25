
"""
Private storage backend for DeCode bug-report screenshots.

Storage behavior:
- Local private filesystem by default.
- Appwrite private bucket when explicitly enabled.
- Explicit local storage locations override cloud selection.
- No public file URLs.
- Django migration-compatible storage configuration.

Existing local screenshot tests can continue overriding
the storage location.
"""

from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible

from config.appwrite_storage import AppwritePrivateStorage
from security.storage_approval import require_storage_approval
from config.avatar_storage_config import (
    appwrite_avatar_storage_enabled,
)


@deconstructible
class PrivateBugScreenshotStorage(Storage):
    """
    Store bug-report screenshots privately.

    By default, files remain on the local filesystem.

    When DECODE_USE_APPWRITE_STORAGE is explicitly enabled,
    screenshots are stored in the private Appwrite bucket
    under the 'support' namespace.

    Supplying a custom location always selects local storage.
    """

    def __init__(self, location=None):
        self._explicit_location = location is not None

        self._location = (
            str(location)
            if location is not None
            else str(
                Path(settings.BASE_DIR)
                / "private_support_media"
            )
        )

        self.local_storage = FileSystemStorage(
            location=self._location,
            base_url=None,
            allow_overwrite=False,
        )

        self.cloud_storage = AppwritePrivateStorage(
            namespace="support"
        )

    @property
    def location(self):
        """
        Expose the configured local storage location.

        This also preserves compatibility with existing tests
        that assign a temporary directory to storage.location.
        """
        return self._location

    @location.setter
    def location(self, value):
        self._location = str(value)

        self._explicit_location = True

        self.local_storage = FileSystemStorage(
            location=self._location,
            base_url=None,
            allow_overwrite=False,
        )

    @property
    def use_cloud_storage(self):
        """
        Select Appwrite only when explicitly enabled and
        no custom local storage location was provided.
        """
        return (
            not self._explicit_location
            and appwrite_avatar_storage_enabled()
        )

    @property
    def active_storage(self):
        if self.use_cloud_storage:
            return self.cloud_storage

        return self.local_storage

    def generate_filename(self, filename):
        return self.active_storage.generate_filename(
            filename
        )

    def get_available_name(self, name, max_length=None):
        return self.active_storage.get_available_name(
            name,
            max_length=max_length,
        )

    def _open(self, name, mode="rb"):
        return self.active_storage.open(
            name,
            mode=mode,
        )

    def _save(self, name, content):
        require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)
        return self.active_storage.save(
            name,
            content,
        )

    def delete(self, name):
        return self.active_storage.delete(name)

    def exists(self, name):
        return self.active_storage.exists(name)

    def size(self, name):
        return self.active_storage.size(name)

    def url(self, name):
        raise ValueError(
            "Bug screenshots do not have public URLs."
        )

    def get_accessed_time(self, name):
        return self.active_storage.get_accessed_time(
            name
        )

    def get_created_time(self, name):
        return self.active_storage.get_created_time(
            name
        )

    def get_modified_time(self, name):
        return self.active_storage.get_modified_time(
            name
        )
