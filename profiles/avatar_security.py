"""Centralized security inspection for developer avatars."""

from django.core.files.uploadedfile import UploadedFile

from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
    enforce_upload,
)
from security.results import ScanResult, ScanStatus


MAX_AVATAR_BYTES = 5 * 1024 * 1024


def _reject(reason):
    raise UploadRejectedError(
        ScanResult(
            status=ScanStatus.ERROR,
            backend="avatar-security",
            reason_code=reason,
        )
    )


def inspect_avatar_upload(upload) -> VerifiedUpload:
    """Inspect a new avatar without modifying or storing it.

    Existing database-backed avatars must not be passed here.
    The caller must perform authorization and image validation.

    Only the returned verified snapshot may be used for storage.
    """

    if not isinstance(upload, UploadedFile):
        _reject("UPLOAD_INSPECTION_FAILED")

    if (
        type(upload.size) is not int
        or upload.size <= 0
    ):
        _reject("UPLOAD_INSPECTION_FAILED")

    if upload.size > MAX_AVATAR_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    # Independently verify the actual byte length before scanning.
    try:
        position = upload.tell()

        try:
            upload.seek(0, 2)
            actual_size = upload.tell()
        finally:
            upload.seek(position)

            if upload.tell() != position:
                raise OSError("Upload position restoration failed.")

    except Exception as exc:
        raise UploadRejectedError(
            ScanResult(
                status=ScanStatus.ERROR,
                backend="avatar-security",
                reason_code="UPLOAD_INSPECTION_FAILED",
            )
        ) from exc

    if actual_size <= 0:
        _reject("UPLOAD_INSPECTION_FAILED")

    if actual_size > MAX_AVATAR_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if actual_size != upload.size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    verified = enforce_upload(upload)

    if not isinstance(verified, VerifiedUpload):
        _reject("SCANNER_PROTOCOL_ERROR")

    if verified.size > MAX_AVATAR_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if verified.size != actual_size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    return verified
