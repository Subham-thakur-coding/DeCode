"""Centralized malware enforcement for workspace file uploads."""

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile

from security.backends.base import MAX_SUPPORTED_FILE_BYTES
from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
    enforce_upload,
)
from security.results import ScanResult, ScanStatus

from .file_validation import validate_workspace_file


def _reject(reason):
    raise UploadRejectedError(
        ScanResult(
            status=ScanStatus.ERROR,
            backend="workspace-security",
            reason_code=reason,
        )
    )


def get_workspace_security_limit():
    """Return the configured workspace limit within scanner capacity."""

    limit = getattr(
        settings,
        "WORKSPACE_MAX_FILE_SIZE",
        None,
    )

    if (
        type(limit) is not int
        or limit <= 0
        or limit > MAX_SUPPORTED_FILE_BYTES
    ):
        _reject("SCANNER_CONFIGURATION_ERROR")

    return limit


def inspect_workspace_upload(upload) -> VerifiedUpload:
    """Inspect a workspace upload without creating storage records.

    The caller must authorize the user before calling this adapter.

    Existing file validation is applied before inspection and
    repeated against the verified snapshot before it is returned.

    Only the returned snapshot may be used for permanent storage.
    """

    limit = get_workspace_security_limit()

    if not isinstance(upload, UploadedFile):
        _reject("UPLOAD_INSPECTION_FAILED")

    declared_size = upload.size

    if type(declared_size) is not int or declared_size <= 0:
        _reject("UPLOAD_INSPECTION_FAILED")

    if declared_size > limit:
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
                backend="workspace-security",
                reason_code="UPLOAD_INSPECTION_FAILED",
            )
        ) from exc

    if actual_size <= 0:
        _reject("UPLOAD_INSPECTION_FAILED")

    if actual_size > limit:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if actual_size != declared_size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    # Preserve existing extension, format and ZIP validation.
    validate_workspace_file(upload)

    verified = enforce_upload(upload)

    if not isinstance(verified, VerifiedUpload):
        _reject("SCANNER_PROTOCOL_ERROR")

    if not verified.result.is_clean:
        _reject("SCANNER_PROTOCOL_ERROR")

    if verified.size > limit:
        _reject("UPLOAD_SIZE_LIMIT_EXCEEDED")

    if verified.size != actual_size:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    if verified.name != upload.name:
        _reject("UPLOAD_INTEGRITY_MISMATCH")

    # Validate the exact approved content, not just the original
    # mutable request stream.
    with verified.open_upload() as approved:
        validate_workspace_file(approved)

    return verified
