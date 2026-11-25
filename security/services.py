"""Centralized, fail-closed upload inspection for DeCode."""

import hashlib
import logging
import time
from io import BytesIO

from security.backends.base import (
    BaseScannerBackend,
    ScannerVerdict,
)
from security.exceptions import (
    ScannerConfigurationError,
    ScannerProtocolError,
    ScannerTimeoutError,
    ScannerUnavailableError,
    UploadInspectionError,
    UploadLimitExceededError,
)
from security.results import ScanResult, ScanStatus


logger = logging.getLogger(__name__)


class UploadScanningService:
    """Inspect bounded uploads using a configured scanner backend.

    The original stream remains owned by the caller.

    A bounded in-memory snapshot ensures that fingerprinting and
    antivirus scanning inspect the same bytes.

    Upload integration must preserve the inspected content until
    storage and must never accept a non-clean result.
    """

    def __init__(self, backend: BaseScannerBackend):
        if not isinstance(backend, BaseScannerBackend):
            raise TypeError("Invalid scanner backend.")

        name = backend.name

        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 64
        ):
            raise ScannerConfigurationError(
                "Invalid scanner backend name."
            )

        self._backend = backend
        self._backend_name = name

    @property
    def backend(self):
        return self._backend

    def _snapshot(self, stream):
        """Read a bounded snapshot and restore the original position."""

        limits = self._backend.limits

        try:
            original_position = stream.tell()
        except Exception as exc:
            raise UploadInspectionError(
                "Upload position could not be determined."
            ) from exc

        snapshot = BytesIO()
        digest = hashlib.sha256()
        total = 0

        try:
            try:
                stream.seek(0)

                while True:
                    read_size = min(
                        limits.chunk_bytes,
                        limits.max_file_bytes - total + 1,
                    )

                    chunk = stream.read(read_size)

                    if not isinstance(chunk, bytes):
                        raise UploadInspectionError(
                            "Upload must contain binary data."
                        )

                    if len(chunk) > read_size:
                        raise UploadInspectionError(
                            "Invalid upload read size."
                        )

                    if not chunk:
                        break

                    total += len(chunk)

                    if total > limits.max_file_bytes:
                        raise UploadLimitExceededError(
                            "Upload exceeded inspection limit."
                        )

                    snapshot.write(chunk)
                    digest.update(chunk)

                if total == 0:
                    raise UploadInspectionError(
                        "Empty uploads cannot be inspected."
                    )

            finally:
                try:
                    stream.seek(original_position)

                    if stream.tell() != original_position:
                        raise OSError(
                            "Unexpected restored stream position."
                        )

                except Exception as exc:
                    raise UploadInspectionError(
                        "Upload position could not be restored."
                    ) from exc

            snapshot.seek(0)

            return snapshot, digest.hexdigest(), total

        except (
            UploadInspectionError,
            UploadLimitExceededError,
        ):
            snapshot.close()
            raise

        except Exception as exc:
            snapshot.close()

            raise UploadInspectionError(
                "Upload inspection failed."
            ) from exc

    def scan(self, stream) -> ScanResult:
        """Return a normalized result without accepting unsafe files."""

        started = time.perf_counter()
        fingerprint = ""
        size_bytes = 0
        signature = ""
        snapshot = None
        status = ScanStatus.ERROR
        reason = "SCAN_INTERNAL_ERROR"

        try:
            snapshot, fingerprint, size_bytes = self._snapshot(
                stream
            )

            verdict = self._backend.scan(snapshot)

            if not isinstance(verdict, ScannerVerdict):
                raise ScannerProtocolError(
                    "Invalid scanner verdict."
                )

            if snapshot.closed:
                raise ScannerProtocolError(
                    "Scanner violated stream ownership."
                )

            if (
                verdict.status is ScanStatus.CLEAN
                and snapshot.tell() != size_bytes
            ):
                raise ScannerProtocolError(
                    "Scanner did not consume the complete upload."
                )

            status = verdict.status
            reason = verdict.reason_code
            signature = verdict.signature

        except UploadLimitExceededError:
            reason = "UPLOAD_SIZE_LIMIT_EXCEEDED"

        except ScannerTimeoutError:
            reason = "SCANNER_TIMEOUT"

        except ScannerUnavailableError:
            reason = "SCANNER_UNAVAILABLE"

        except ScannerProtocolError:
            reason = "SCANNER_PROTOCOL_ERROR"

        except ScannerConfigurationError:
            reason = "SCANNER_CONFIGURATION_ERROR"

        except UploadInspectionError:
            reason = "UPLOAD_INSPECTION_FAILED"

        except Exception:
            reason = "SCAN_INTERNAL_ERROR"

        finally:
            if snapshot is not None:
                snapshot.close()

        result = ScanResult(
            status=status,
            backend=self._backend_name,
            reason_code=reason,
            sha256=fingerprint,
            size_bytes=size_bytes,
            signature=signature,
            duration_ms=round(
                (time.perf_counter() - started) * 1000,
                3,
            ),
        )

        if result.is_operational_error:
            logger.warning(
                "Upload inspection blocked: backend=%s reason=%s",
                result.backend,
                result.reason_code,
            )

        return result