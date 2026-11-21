
"""
Storage identity protection for DeCode workspace files.

This module identifies the configured private storage destination
and validates whether a stored deletion instruction targets it.

No files are deleted.
No network requests are performed.
No API credentials are included in storage identities.
"""

import hashlib
import json
import posixpath
from pathlib import Path

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation

from config.appwrite_client import AppwriteClient
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_deletion_models import StorageDeletionTask


def _fingerprint(payload):
    """
    Return a deterministic SHA-256 fingerprint.

    Payloads must contain destination identifiers only.
    Never include passwords, tokens, or API keys.
    """

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def validate_workspace_storage_name(name):
    """
    Validate a relative POSIX workspace storage filename.

    Reject absolute paths, traversal, backslashes, and
    noncanonical path representations.
    """

    if not isinstance(name, str) or not name:
        raise SuspiciousFileOperation(
            "A valid workspace storage filename is required."
        )

    if "\x00" in name or "\\" in name:
        raise SuspiciousFileOperation(
            "Invalid workspace storage filename."
        )

    if name.startswith("/"):
        raise SuspiciousFileOperation(
            "Absolute workspace storage paths are prohibited."
        )

    normalized = posixpath.normpath(name)

    if normalized != name:
        raise SuspiciousFileOperation(
            "Noncanonical workspace storage filename."
        )

    parts = name.split("/")

    if any(part in {"", ".", ".."} for part in parts):
        raise SuspiciousFileOperation(
            "Unsafe workspace storage path."
        )

    if ":" in parts[0]:
        raise SuspiciousFileOperation(
            "Drive-qualified workspace paths are prohibited."
        )

    if not name.startswith("projects/"):
        raise SuspiciousFileOperation(
            "Workspace files must use the projects namespace."
        )

    return name


def get_workspace_storage_identity(storage=None):
    """
    Identify the active workspace storage destination.

    Returns:
        (storage_backend, storage_identity)

    The identity is a destination fingerprint.
    """

    if storage is None:
        storage = WorkspacePrivateStorage()

    if not isinstance(storage, WorkspacePrivateStorage):
        raise TypeError(
            "Expected WorkspacePrivateStorage."
        )

    if storage.use_cloud_storage:
        client = AppwriteClient()

        payload = {
            "version": 1,
            "backend": "APPWRITE",
            "endpoint": client.endpoint,
            "project_id": client.project_id,
            "bucket_id": client.bucket_id,
            "namespace": "workspace",
        }

        backend = StorageDeletionTask.StorageBackend.APPWRITE

    else:
        root = (
            storage.location
            if storage.location is not None
            else settings.WORKSPACE_PRIVATE_ROOT
        )

        resolved_root = str(
            Path(root).resolve(strict=False)
        )

        payload = {
            "version": 1,
            "backend": "LOCAL",
            "root": resolved_root,
            "namespace": "workspace",
        }

        backend = StorageDeletionTask.StorageBackend.LOCAL

    identity = "v1:" + _fingerprint(payload)

    return backend, identity


def workspace_storage_identity_matches(
    *,
    storage_backend,
    storage_identity,
    storage=None,
):
    """
    Check whether a recorded destination matches the
    currently configured workspace storage destination.

    Mismatches return False.
    Invalid current configuration raises an exception.
    """

    current_backend, current_identity = (
        get_workspace_storage_identity(storage=storage)
    )

    return (
        storage_backend == current_backend
        and storage_identity == current_identity
    )
