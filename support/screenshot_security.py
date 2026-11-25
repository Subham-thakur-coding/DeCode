"""Centralized malware inspection for bug report screenshots."""

from django.core.files.uploadedfile import UploadedFile

from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
    enforce_upload,
)
from security.results import ScanResult, ScanStatus


MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024


def _reject(reason):
    raise UploadRejectedError(
        ScanResult(
            status=ScanStatus.ERROR,
            backend="screenshot-security",
            reason_code=reason,
        )
    )


def inspect_screenshot_upload(upload) -> VerifiedUpload:
    """Inspect a validated screenshot without storing it.

    Authentication, form validation and rate limiting must
    be performed by the caller before invoking this adapter.

    Only the returned verified snapshot may be stored.
    """

    if not isinstance(upload, UploadedFile):
        _reject("UPLOAD_INSPECTION_FAILED")

    declared_size = upload.size

    if type(declared_size) is not int or declared_size <= 0:
        _reject("UPLOAD_INSPECTION_FAILED")

    if declared_size > MAX_SCREENSHOT_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    try:
        position = upload.tell()

        try:
            upload.seek(0, 2)
            actual_size = upload.tell()
        finally:
            upload.seek(position)

            if upload.tell() != position:
                raise OSError(
                    "Upload position restoration failed."
                )

    except Exception as exc:
        raise UploadRejectedError(
            ScanResult(
                status=ScanStatus.ERROR,
                backend="screenshot-security",
                reason_code="UPLOAD_INSPECTION_FAILED",
            )
        ) from exc

    if actual_size <= 0:
        _reject("UPLOAD_INSPECTION_FAILED")

    if actual_size > MAX_SCREENSHOT_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if actual_size != declared_size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    verified = enforce_upload(upload)

    if not isinstance(verified, VerifiedUpload):
        _reject("SCANNER_PROTOCOL_ERROR")

    if not verified.result.is_clean:
        _reject("SCANNER_PROTOCOL_ERROR")

    if verified.size > MAX_SCREENSHOT_BYTES:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if verified.size != actual_size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    return verified
