
"""
DeCode private workspace resource storage.

Supports:
- Local private filesystem storage during development
- Private Appwrite storage when explicitly enabled
- Explicit local storage locations for isolated tests
- POSIX-style cloud storage filenames
- No public file URLs
- Exact-filename uploads for durable upload journaling

Ordinary Django storage.save() behavior remains unchanged.
"""

import os
import posixpath
import stat
from pathlib import Path

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible

from config.appwrite_storage import AppwritePrivateStorage
from config.avatar_storage_config import (
    appwrite_avatar_storage_enabled,
)


@deconstructible
class WorkspacePrivateStorage(Storage):
    """
    Private storage for workspace resource files.

    Local storage is the default. Appwrite is used only
    when explicitly enabled.

    An explicit location always selects local storage.

    save_exact() provides strict filename preservation
    for durable workspace upload journaling.
    """

    MAX_EXACT_FILENAME_LENGTH = 500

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
        return self.active_storage.open(name, mode)

    def _save(self, name, content):
        from security.storage_approval import require_storage_approval
        approval = require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)

        return self.active_storage._save(name, content)

    # ======================================================
    # EXACT-FILENAME UPLOAD
    # ======================================================

    def save_exact(self, name, content):
        """
        Save content without automatic filename renaming.

        The caller is responsible for registering a durable
        upload intent before invoking this operation.
        """

        from security.storage_approval import require_storage_approval
        approval = require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)

        from workspace.services.storage_identity import (
            validate_workspace_storage_name,
        )

        validate_workspace_storage_name(name)

        if len(name) > self.MAX_EXACT_FILENAME_LENGTH:
            raise SuspiciousFileOperation(
                "Workspace storage filename exceeds "
                "the maximum permitted length."
            )

        if content is None:
            raise ValueError(
                "File content is required."
            )

        if self.use_cloud_storage:
            result = self.cloud_storage._save(
                name,
                content,
            )

            if result != name:
                raise SuspiciousFileOperation(
                    "Cloud storage returned an unexpected "
                    "filename."
                )

            return name

        return self._save_local_exact(name, content)

    @staticmethod
    def _file_identity(stat_result):
        """
        Identify a filesystem entry using its device
        and inode/file index.

        A different identity means the pathname no longer
        refers to the original upload.
        """

        return (
            stat_result.st_dev,
            stat_result.st_ino,
        )

    @classmethod
    def _remove_owned_partial_file(
        cls,
        destination,
        original_identity,
    ):
        """
        Best-effort cleanup of a file owned by this upload.

        Never remove a destination whose filesystem identity
        differs from the original file.

        This is not an atomic compare-and-delete operation.
        """

        if original_identity is None:
            return

        try:
            current = destination.lstat()
        except FileNotFoundError:
            return
        except OSError:
            return

        if cls._file_identity(current) != original_identity:
            return

        try:
            destination.unlink()
        except OSError:
            pass

    def _save_local_exact(self, name, content):
        """
        Create the exact local filename exclusively.

        Preserve existing files and avoid deleting unrelated
        replacement files during failed-upload cleanup.
        """

        from security.storage_approval import require_storage_approval
        approval = require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)

        local = self.local_storage

        root = Path(local.location).resolve(
            strict=False
        )

        destination = Path(local.path(name))

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        resolved_parent = destination.parent.resolve(
            strict=True
        )

        try:
            resolved_parent.relative_to(root)
        except ValueError as exc:
            raise SuspiciousFileOperation(
                "Workspace storage path escapes "
                "the private storage root."
            ) from exc

        destination = resolved_parent / destination.name

        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
        )

        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY

        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW

        descriptor = os.open(
            destination,
            flags,
            0o600,
        )

        original_identity = self._file_identity(
            os.fstat(descriptor)
        )

        try:
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = None

                for chunk in content.chunks():
                    if isinstance(chunk, str):
                        raise TypeError(
                            "Exact workspace uploads "
                            "require binary content."
                        )

                    handle.write(chunk)

            permissions = getattr(
                settings,
                "FILE_UPLOAD_PERMISSIONS",
                None,
            )

            if permissions is not None:
                os.chmod(
                    destination,
                    stat.S_IMODE(permissions),
                )

            return name

        except BaseException:
            self._remove_owned_partial_file(
                destination,
                original_identity,
            )
            raise

        finally:
            if descriptor is not None:
                os.close(descriptor)

    # ======================================================
    # STANDARD PRIVATE STORAGE OPERATIONS
    # ======================================================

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
