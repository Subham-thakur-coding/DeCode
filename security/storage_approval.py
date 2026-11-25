"""Process-local approval tracking for verified uploads."""

import hashlib
import logging
import weakref
from dataclasses import dataclass
from threading import RLock

from security.exceptions import UploadSecurityError
from security.results import ScanResult
from security.streams import (
    ReadOnlyUploadStream,
    VerifiedUploadedFile,
)


logger = logging.getLogger(__name__)


class StorageApprovalError(UploadSecurityError):
    """Storage content lacks valid inspection approval."""


@dataclass(frozen=True, slots=True)
class StorageApproval:
    sha256: str
    size_bytes: int
    name: str
    content_type: str | None
    charset: str | None


class _IdentityRegistry:
    """Track object identities without retaining uploaded files."""

    def __init__(self):
        self._entries = {}
        self._lock = RLock()

    def register(self, obj, approval):
        identity = id(obj)

        def cleanup(reference):
            with self._lock:
                current = self._entries.get(identity)

                if current is not None and current[0] is reference:
                    self._entries.pop(identity, None)

        reference = weakref.ref(obj, cleanup)

        with self._lock:
            self._entries[identity] = (
                reference,
                approval,
            )

    def lookup(self, obj):
        with self._lock:
            entry = self._entries.get(id(obj))

            if entry is None:
                return None

            reference, approval = entry

            if reference() is not obj:
                return None

            return approval


_snapshots = _IdentityRegistry()
_uploads = _IdentityRegistry()


def _reject():
    logger.warning(
        "Storage write blocked: invalid upload approval."
    )

    raise StorageApprovalError(
        "File has no valid storage approval."
    )


def _matches(content, approval):
    return (
        type(content) is bytes
        and len(content) == approval.size_bytes
        and hashlib.sha256(content).hexdigest()
        == approval.sha256
    )


def _register_scanned_snapshot(snapshot):
    """Called after successful centralized inspection."""

    result = snapshot.result

    if not isinstance(result, ScanResult):
        _reject()

    if not result.is_clean:
        _reject()

    approval = StorageApproval(
        sha256=result.sha256,
        size_bytes=result.size_bytes,
        name=snapshot.name,
        content_type=snapshot.content_type,
        charset=snapshot.charset,
    )

    if not _matches(snapshot.content, approval):
        _reject()

    _snapshots.register(snapshot, approval)


def _bind_approved_upload(snapshot, upload):
    """Transfer existing snapshot approval to a new stream."""

    approval = _snapshots.lookup(snapshot)

    if approval is None:
        return

    if not _matches(snapshot.content, approval):
        _reject()

    if type(upload) is not VerifiedUploadedFile:
        _reject()

    _uploads.register(upload, approval)

    require_storage_approval(upload)


def require_storage_approval(upload):
    """Verify approval, metadata and complete content integrity."""

    if type(upload) is not VerifiedUploadedFile:
        _reject()

    approval = _uploads.lookup(upload)

    if approval is None:
        _reject()

    try:
        if type(upload.file) is not ReadOnlyUploadStream:
            _reject()

        if upload.closed:
            _reject()

        if (
            type(upload.size) is not int
            or upload.size != approval.size_bytes
            or upload.name != approval.name
            or upload.content_type != approval.content_type
            or upload.charset != approval.charset
        ):
            _reject()

        content = upload.file.getvalue()

        if not _matches(content, approval):
            _reject()

    except StorageApprovalError:
        raise

    except Exception as exc:
        raise StorageApprovalError(
            "File approval could not be verified."
        ) from exc

    return approval
