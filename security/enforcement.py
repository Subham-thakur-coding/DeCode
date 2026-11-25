"""Fail-closed enforcement for DeCode file uploads."""

import hashlib
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO

from django.core.files.uploadedfile import UploadedFile

from security.exceptions import (
    ScannerConfigurationError,
    UploadSecurityError,
)
from security.factory import create_scanning_service
from security.results import ScanResult, ScanStatus
from security.services import UploadScanningService
from security.streams import VerifiedUploadedFile
from security.storage_approval import (
    _bind_approved_upload,
    _register_scanned_snapshot,
)


logger = logging.getLogger(__name__)


class UploadRejectedError(UploadSecurityError):
    """A file was not approved for storage."""

    def __init__(self, result: ScanResult):
        if not isinstance(result, ScanResult):
            raise TypeError("Invalid security result.")

        if result.is_clean:
            raise ValueError("Clean uploads cannot be rejected.")

        self.result = result

        super().__init__(
            "Upload blocked by security inspection."
        )

    @property
    def requires_incident(self):
        return self.result.requires_incident


@dataclass(frozen=True, slots=True, weakref_slot=True)
class VerifiedUpload:
    """Immutable approved bytes and their verified fingerprint."""

    content: bytes
    result: ScanResult
    name: str
    content_type: str | None = None
    charset: str | None = None

    def __post_init__(self):
        if not isinstance(self.content, bytes):
            raise TypeError("Verified content must be immutable bytes.")

        if not isinstance(self.result, ScanResult):
            raise TypeError("Invalid scan result.")

        if not self.result.is_clean:
            raise ValueError("Upload has not passed security inspection.")

        if not self.content:
            raise ValueError("Verified upload cannot be empty.")

        if len(self.content) != self.result.size_bytes:
            raise ValueError("Verified upload size mismatch.")

        if hashlib.sha256(self.content).hexdigest() != self.result.sha256:
            raise ValueError("Verified upload fingerprint mismatch.")

        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Invalid upload filename.")

    @property
    def size(self):
        return len(self.content)

    def create_upload(self):
        upload = VerifiedUploadedFile(
            content=self.content,
            name=self.name,
            content_type=self.content_type,
            charset=self.charset,
        )

        try:
            _bind_approved_upload(self, upload)
        except Exception:
            upload.close()
            raise

        return upload

    @contextmanager
    def open_upload(self):
        upload = self.create_upload()

        try:
            yield upload
        finally:
            upload.close()


def _error_result(reason, backend="enforcement"):
    logger.warning(
        "Upload enforcement blocked: backend=%s reason=%s",
        backend,
        reason,
    )

    return ScanResult(
        status=ScanStatus.ERROR,
        backend=backend,
        reason_code=reason,
    )


class UploadEnforcementService:
    """Prepare verified content without persisting uploaded files."""

    def __init__(self, scanning_service: UploadScanningService):
        if not isinstance(
            scanning_service,
            UploadScanningService,
        ):
            raise TypeError("Invalid upload scanning service.")

        self._scanning_service = scanning_service

    def _read_content(self, upload):
        limits = self._scanning_service.backend.limits

        try:
            original_position = upload.tell()
        except Exception as exc:
            raise UploadRejectedError(
                _error_result("UPLOAD_INSPECTION_FAILED")
            ) from exc

        chunks = []
        total = 0

        try:
            try:
                upload.seek(0)

                while True:
                    requested = min(
                        limits.chunk_bytes,
                        limits.max_file_bytes - total + 1,
                    )

                    chunk = upload.read(requested)

                    if not isinstance(chunk, bytes):
                        raise UploadRejectedError(
                            _error_result(
                                "UPLOAD_INSPECTION_FAILED"
                            )
                        )

                    if len(chunk) > requested:
                        raise UploadRejectedError(
                            _error_result(
                                "UPLOAD_INSPECTION_FAILED"
                            )
                        )

                    if not chunk:
                        break

                    total += len(chunk)

                    if total > limits.max_file_bytes:
                        raise UploadRejectedError(
                            _error_result(
                                "UPLOAD_SIZE_LIMIT_EXCEEDED"
                            )
                        )

                    chunks.append(chunk)

                if total == 0:
                    raise UploadRejectedError(
                        _error_result(
                            "UPLOAD_INSPECTION_FAILED"
                        )
                    )

            finally:
                upload.seek(original_position)

                if upload.tell() != original_position:
                    raise OSError(
                        "Upload position restoration failed."
                    )

        except UploadRejectedError:
            raise

        except Exception as exc:
            raise UploadRejectedError(
                _error_result("UPLOAD_INSPECTION_FAILED")
            ) from exc

        return b"".join(chunks)

    def inspect(self, upload) -> VerifiedUpload:
        """Return approved bytes or raise a structured rejection."""

        if not isinstance(upload, UploadedFile):
            raise UploadRejectedError(
                _error_result("UPLOAD_INSPECTION_FAILED")
            )

        content = self._read_content(upload)

        with BytesIO(content) as stream:
            result = self._scanning_service.scan(stream)

        if not isinstance(result, ScanResult):
            raise UploadRejectedError(
                _error_result("SCANNER_PROTOCOL_ERROR")
            )

        if not result.is_clean:
            raise UploadRejectedError(result)

        if (
            result.size_bytes != len(content)
            or result.sha256
            != hashlib.sha256(content).hexdigest()
        ):
            raise UploadRejectedError(
                _error_result("UPLOAD_INTEGRITY_MISMATCH")
            )

        try:
            verified = VerifiedUpload(
                content=content,
                result=result,
                name=upload.name,
                content_type=upload.content_type,
                charset=upload.charset,
            )

            _register_scanned_snapshot(verified)

            return verified

        except (TypeError, ValueError) as exc:
            raise UploadRejectedError(
                _error_result("UPLOAD_INSPECTION_FAILED")
            ) from exc


def enforce_upload(upload, *, environment=None):
    """Application entry point with no insecure scanner fallback."""

    try:
        scanning_service = create_scanning_service(environment)

    except ScannerConfigurationError as exc:
        raise UploadRejectedError(
            _error_result("SCANNER_CONFIGURATION_ERROR")
        ) from exc

    service = UploadEnforcementService(scanning_service)

    return service.inspect(upload)