
"""
DeCode developer avatar storage.

Supports:
- Local filesystem storage during development
- Private Appwrite storage when explicitly enabled
- Windows-safe Django filename generation
- POSIX-style paths for Appwrite
- Django-controlled avatar URLs

Appwrite is never activated automatically.
"""

import posixpath

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible

from config.appwrite_storage import AppwritePrivateStorage
from security.storage_approval import require_storage_approval
from config.avatar_storage_config import (
    appwrite_avatar_storage_enabled,
)


@deconstructible
class DeveloperAvatarStorage(Storage):
    """
    Storage adapter for developer profile pictures.

    Local mode uses Django FileSystemStorage.
    Cloud mode uses the private Appwrite avatars namespace.
    """

    def __init__(self):
        self._local_storage = None
        self._cloud_storage = None

    @property
    def local_storage(self):
        if self._local_storage is None:
            self._local_storage = FileSystemStorage()

        return self._local_storage

    @property
    def cloud_storage(self):
        if self._cloud_storage is None:
            self._cloud_storage = AppwritePrivateStorage(
                namespace="avatars",
            )

        return self._cloud_storage

    @property
    def active_storage(self):
        if appwrite_avatar_storage_enabled():
            return self.cloud_storage

        return self.local_storage

    def generate_filename(self, filename):
        """
        Generate a safe filename for the active backend.

        In cloud mode, avoid Django's default Windows
        path handling by generating a POSIX-style path.

        Do not silently normalize backslashes or unsafe
        paths supplied by callers.
        """
        if not appwrite_avatar_storage_enabled():
            return self.local_storage.generate_filename(
                filename
            )

        if not isinstance(filename, str) or not filename:
            raise SuspiciousFileOperation(
                "A valid avatar filename is required."
            )

        if "\\" in filename:
            raise SuspiciousFileOperation(
                "Backslashes are not permitted in cloud "
                "avatar filenames."
            )

        normalized = posixpath.normpath(filename)

        if normalized != filename:
            raise SuspiciousFileOperation(
                "Unsafe avatar filename."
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
        return self.active_storage.open(name, mode)

    def _save(self, name, content):
        require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)
        return self.active_storage._save(name, content)

    def delete(self, name):
        return self.active_storage.delete(name)

    def exists(self, name):
        return self.active_storage.exists(name)

    def size(self, name):
        return self.active_storage.size(name)

    def url(self, name):
        """
        Local mode preserves Django's media URLs.

        Cloud mode must not expose a direct file URL.
        The DeveloperAvatarFieldFile generates the
        profile-based Django URL instead.
        """
        if not appwrite_avatar_storage_enabled():
            return self.local_storage.url(name)

        raise ValueError(
            "Private Appwrite avatars do not have "
            "direct storage URLs."
        )

    def get_modified_time(self, name):
        return self.active_storage.get_modified_time(name)

    def get_created_time(self, name):
        return self.active_storage.get_created_time(name)
