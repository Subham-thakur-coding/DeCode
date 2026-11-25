
"""
DeCode Appwrite-backed Django private file storage.

Supports:
- Private Appwrite Storage
- Django FileField and ImageField operations
- Windows-safe filename collision handling
- POSIX-style storage paths
- Deterministic Appwrite file identifiers
- File metadata, reading, saving, and deletion

This backend is not automatically activated.
"""

import hashlib
import io
import mimetypes
import posixpath
import secrets
from datetime import datetime

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

from config.appwrite_client import (
    AppwriteAPIError,
    AppwriteClient,
)


@deconstructible
class AppwritePrivateStorage(Storage):
    """
    Private Django storage backed by Appwrite.

    All namespaces share one Appwrite bucket, but receive
    different deterministic file ID prefixes.
    """

    VALID_NAMESPACES = {
        "avatars": "av",
        "workspace": "ws",
        "support": "sp",
    }

    def __init__(self, namespace="workspace"):
        if namespace not in self.VALID_NAMESPACES:
            raise ValueError(
                "Invalid Appwrite storage namespace."
            )

        self.namespace = namespace
        self.prefix = self.VALID_NAMESPACES[namespace]

    @property
    def client(self):
        """
        Initialize lazily so Django can import models
        without immediately requiring Appwrite credentials.
        """
        return AppwriteClient()

    def _normalize_name(self, name):
        """
        Require safe, relative POSIX-style storage names.

        Never silently normalize traversal or absolute paths.
        """
        if not isinstance(name, str) or not name:
            raise SuspiciousFileOperation(
                "A valid storage filename is required."
            )

        if (
            name.startswith("/")
            or "\\" in name
            or "\x00" in name
        ):
            raise SuspiciousFileOperation(
                "Unsafe storage filename."
            )

        parts = name.split("/")

        if any(
            part in ("", ".", "..")
            for part in parts
        ):
            raise SuspiciousFileOperation(
                "Unsafe storage filename."
            )

        normalized = posixpath.normpath(name)

        if normalized != name:
            raise SuspiciousFileOperation(
                "Unsafe storage filename."
            )

        return normalized

    def _file_id(self, name):
        """
        Map a storage path to a stable Appwrite ID.

        2-character namespace + underscore +
        32-character SHA-256 prefix = 35 characters.
        """
        name = self._normalize_name(name)

        source = (
            f"{self.namespace}:{name}"
        ).encode("utf-8")

        digest = hashlib.sha256(
            source
        ).hexdigest()[:32]

        return f"{self.prefix}_{digest}"

    def get_available_name(self, name, max_length=None):
        """
        Generate collision-free names using POSIX paths.

        Supports:
        - Existing filename collisions
        - Maximum filename lengths
        - Windows-safe path separators
        """
        name = self._normalize_name(name)

        directory, filename = posixpath.split(name)
        stem, extension = posixpath.splitext(filename)

        if max_length is not None:
            if not isinstance(max_length, int) or max_length <= 0:
                raise ValueError(
                    "max_length must be a positive integer."
                )

        def make_name(candidate_stem, suffix=""):
            candidate_filename = (
                candidate_stem + suffix + extension
            )

            if directory:
                return posixpath.join(
                    directory,
                    candidate_filename,
                )

            return candidate_filename

        def available_stem_length(suffix=""):
            if max_length is None:
                return None

            directory_length = (
                len(directory) + 1
                if directory
                else 0
            )

            return (
                max_length
                - directory_length
                - len(extension)
                - len(suffix)
            )

        # First attempt to retain the original filename.
        if (
            (max_length is None or len(name) <= max_length)
            and not self.exists(name)
        ):
            return name

        # Generate a unique filename when the original
        # already exists or exceeds max_length.
        for _ in range(100):
            suffix = "_" + secrets.token_urlsafe(6)

            permitted = available_stem_length(suffix)

            if permitted is not None:
                if permitted <= 0:
                    raise SuspiciousFileOperation(
                        "Unable to generate a filename "
                        "within max_length."
                    )

                candidate_stem = stem[:permitted]
            else:
                candidate_stem = stem

            candidate = make_name(
                candidate_stem,
                suffix,
            )

            candidate = self._normalize_name(
                candidate
            )

            if (
                (max_length is None or len(candidate) <= max_length)
                and not self.exists(candidate)
            ):
                return candidate

        raise FileExistsError(
            "Unable to generate an available storage filename."
        )

    def _open(self, name, mode="rb"):
        name = self._normalize_name(name)

        if mode not in ("rb", "r"):
            raise ValueError(
                "Appwrite storage supports read-only "
                "file opening."
            )

        try:
            content = self.client.download_file(
                self._file_id(name)
            )
        except AppwriteAPIError as exc:
            if exc.status_code == 404:
                raise FileNotFoundError(
                    name
                ) from exc
            raise

        if mode == "r":
            return io.TextIOWrapper(
                io.BytesIO(content),
                encoding="utf-8",
            )

        return ContentFile(
            content,
            name=name,
        )

    def _save(self, name, content):
        from security.storage_approval import require_storage_approval
        approval = require_storage_approval(content)
        from security.canonical_storage import create_canonical_upload
        content = create_canonical_upload(content)

        name = self._normalize_name(name)

        file_id = self._file_id(name)
        client = self.client

        if client.file_exists(file_id):
            raise FileExistsError(
                "A file already exists at this path."
            )

        content.open("rb")

        try:
            size = content.size

            if size <= 0:
                raise ValueError(
                    "Empty files cannot be uploaded."
                )

            if size > client.MAX_UPLOAD_SIZE:
                raise ValueError(
                    "File exceeds the configured "
                    "upload limit."
                )

            content_type = (
                mimetypes.guess_type(name)[0]
                or "application/octet-stream"
            )

            result = client.upload_stream(
                file_id=file_id,
                stream=content,
                size=size,
                filename=posixpath.basename(name),
                content_type=content_type,
            )

            if result.get("$id") != file_id:
                raise AppwriteAPIError(
                    "Appwrite returned an unexpected "
                    "file identifier."
                )

            return name

        finally:
            content.close()

    def delete(self, name):
        if not name:
            return

        file_id = self._file_id(name)

        try:
            self.client.delete_file(file_id)
        except AppwriteAPIError as exc:
            if exc.status_code != 404:
                raise

    def exists(self, name):
        return self.client.file_exists(
            self._file_id(name)
        )

    def size(self, name):
        metadata = self.client.get_file(
            self._file_id(name)
        )

        return int(
            metadata["sizeOriginal"]
        )

    def url(self, name):
        """
        Private files cannot expose direct Appwrite URLs.
        """
        raise ValueError(
            "Private Appwrite files do not have public URLs."
        )

    def get_modified_time(self, name):
        metadata = self.client.get_file(
            self._file_id(name)
        )

        timestamp = metadata.get("$updatedAt")

        if not timestamp:
            raise NotImplementedError(
                "Modification timestamp unavailable."
            )

        return datetime.fromisoformat(
            timestamp.replace("Z", "+00:00")
        )

    def get_created_time(self, name):
        metadata = self.client.get_file(
            self._file_id(name)
        )

        timestamp = metadata.get("$createdAt")

        if not timestamp:
            raise NotImplementedError(
                "Creation timestamp unavailable."
            )

        return datetime.fromisoformat(
            timestamp.replace("Z", "+00:00")
        )
