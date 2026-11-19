
"""
DeCode private workspace resource storage.

Supports:
- Local private filesystem storage during development
- Private Appwrite storage when explicitly enabled
- Explicit local storage locations for isolated tests
- POSIX-style cloud storage filenames
- No public file URLs

Appwrite is never activated automatically.
"""

import posixpath

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import (
    FileSystemStorage,
    Storage,
)
from django.utils.deconstruct import deconstructible

from config.appwrite_storage import AppwritePrivateStorage
from config.avatar_storage_config import (
    appwrite_avatar_storage_enabled,
)


@deconstructible
class WorkspacePrivateStorage(Storage):
    """
    Private storage for workspace resource files.

    Default behavior:
        Local filesystem when cloud storage is disabled.
        Appwrite when cloud storage is explicitly enabled.

    Supplying location always selects local filesystem
    storage, including when Appwrite is enabled.

    Files must be accessed through authorized Django
    download views.
    """

    def __init__(self, location=None):
        self.location = location

        self._local_storage = None
        self._cloud_storage = None

    @property
    def local_storage(self):
        if self._local_storage is None:
            self._local_storage = FileSystemStorage(
                location=(
                    self.location
                    if self.location is not None
                    else settings.WORKSPACE_PRIVATE_ROOT
                ),
                base_url=None,
                allow_overwrite=False,
            )

        return self._local_storage

    @property
    def cloud_storage(self):
        if self._cloud_storage is None:
            self._cloud_storage = AppwritePrivateStorage(
                namespace="workspace",
            )

        return self._cloud_storage

    @property
    def use_cloud_storage(self):
        if self.location is not None:
            return False

        return appwrite_avatar_storage_enabled()

    @property
    def active_storage(self):
        if self.use_cloud_storage:
            return self.cloud_storage

        return self.local_storage

    def generate_filename(self, filename):
        """
        Generate filenames using the active backend.

        Cloud filenames must use POSIX separators.
        """

        if not self.use_cloud_storage:
            return self.local_storage.generate_filename(
                filename
            )

        if not isinstance(filename, str) or not filename:
            raise SuspiciousFileOperation(
                "A valid workspace filename is required."
            )

        if "\\" in filename:
            raise SuspiciousFileOperation(
                "Backslashes are not permitted in "
                "cloud workspace filenames."
            )

        normalized = posixpath.normpath(filename)

        if normalized != filename:
            raise SuspiciousFileOperation(
                "Unsafe workspace filename."
            )

        return self.cloud_storage._normalize_name(
            normalized
        )

    def get_available_name(self, name, max_length=None):
        return self.active_storage.get_available_name(
            name,
            max_length=max_length,
        )

    def _open(self, name, mode="rb"):
        return self.active_storage.open(
            name,
            mode,
        )

    def _save(self, name, content):
        return self.active_storage._save(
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
            "Private workspace files do not have public URLs."
        )

    def get_created_time(self, name):
        return self.active_storage.get_created_time(name)

    def get_modified_time(self, name):
        return self.active_storage.get_modified_time(name)
