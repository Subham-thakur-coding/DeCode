"""Tests for centralized upload enforcement."""

import hashlib
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from security.backends.base import (
    BaseScannerBackend,
    ScannerHealth,
    ScannerLimits,
    ScannerVerdict,
)
from security.enforcement import (
    UploadEnforcementService,
    UploadRejectedError,
    VerifiedUpload,
    enforce_upload,
)
from security.exceptions import ScannerUnavailableError
from security.results import ScanResult, ScanStatus
from security.services import UploadScanningService

from django.test import override_settings as runtime_test_settings


class ControlledBackend(BaseScannerBackend):

    def __init__(self, verdict=None, limits=None):
        super().__init__(limits)

        self.verdict = verdict or ScannerVerdict(
            ScanStatus.CLEAN,
            "SCAN_CLEAN",
        )

        self.received = None
        self.calls = 0

    @property
    def name(self):
        return "controlled-enforcement"

    def scan(self, stream):
        self.calls += 1
        self.received = stream.read()
        return self.verdict

    def healthcheck(self):
        return ScannerHealth(
            True,
            "SCANNER_READY",
            "controlled-test",
        )


@runtime_test_settings(DEBUG=True)
class UploadEnforcementTests(SimpleTestCase):

    def setUp(self):
        self.content = b"DeCode verified upload content."
        self.backend = ControlledBackend()

        self.scanner = UploadScanningService(
            self.backend
        )

        self.service = UploadEnforcementService(
            self.scanner
        )

        self.upload = SimpleUploadedFile(
            "resource.txt",
            self.content,
            content_type="text/plain",
        )

        self.addCleanup(self.upload.close)

    def test_clean_upload_approved(self):
        verified = self.service.inspect(self.upload)

        self.assertIsInstance(
            verified,
            VerifiedUpload,
        )

        self.assertTrue(verified.result.is_clean)

    def test_exact_content_preserved(self):
        verified = self.service.inspect(self.upload)

        self.assertEqual(
            verified.content,
            self.content,
        )

        self.assertEqual(
            self.backend.received,
            self.content,
        )

    def test_sha256_integrity(self):
        verified = self.service.inspect(self.upload)

        self.assertEqual(
            verified.result.sha256,
            hashlib.sha256(self.content).hexdigest(),
        )

    def test_actual_size_integrity(self):
        self.upload.size = 1

        verified = self.service.inspect(self.upload)

        self.assertEqual(
            verified.size,
            len(self.content),
        )

    def test_original_position_restored(self):
        self.upload.seek(5)

        self.service.inspect(self.upload)

        self.assertEqual(self.upload.tell(), 5)

    def test_original_upload_remains_open(self):
        self.service.inspect(self.upload)

        self.assertFalse(self.upload.closed)

    def test_original_content_unchanged(self):
        self.service.inspect(self.upload)

        self.upload.seek(0)

        self.assertEqual(
            self.upload.read(),
            self.content,
        )

    def test_metadata_preserved(self):
        verified = self.service.inspect(self.upload)

        self.assertEqual(
            verified.name,
            "resource.txt",
        )

        self.assertEqual(
            verified.content_type,
            "text/plain",
        )

    def test_verified_content_is_immutable(self):
        verified = self.service.inspect(self.upload)

        with self.assertRaises(FrozenInstanceError):
            verified.content = b"changed"

    def test_original_mutation_does_not_change_snapshot(self):
        verified = self.service.inspect(self.upload)

        self.upload.seek(0)
        self.upload.write(b"changed")

        self.assertEqual(
            verified.content,
            self.content,
        )

    def test_storage_stream_contains_approved_bytes(self):
        verified = self.service.inspect(self.upload)

        with verified.open_upload() as upload:
            self.assertEqual(
                upload.read(),
                self.content,
            )

            self.assertEqual(
                upload.name,
                self.upload.name,
            )

    def test_storage_stream_closed_after_use(self):
        verified = self.service.inspect(self.upload)

        with verified.open_upload() as upload:
            self.assertFalse(upload.closed)

        self.assertTrue(upload.closed)

    def test_storage_stream_closed_on_exception(self):
        verified = self.service.inspect(self.upload)

        with self.assertRaises(RuntimeError):
            with verified.open_upload() as upload:
                raise RuntimeError("Storage failure")

        self.assertTrue(upload.closed)

    def test_storage_streams_are_independent(self):
        verified = self.service.inspect(self.upload)

        with verified.open_upload() as first:
            first.read(3)

            with verified.open_upload() as second:
                self.assertEqual(second.tell(), 0)
                self.assertEqual(
                    second.read(),
                    self.content,
                )

    def test_infected_upload_rejected(self):
        self.backend.verdict = ScannerVerdict(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test.Signature",
        )

        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            self.service.inspect(self.upload)

        self.assertTrue(
            caught.exception.requires_incident
        )

        self.assertEqual(
            caught.exception.result.status,
            ScanStatus.INFECTED,
        )

    def test_suspicious_upload_rejected(self):
        self.backend.verdict = ScannerVerdict(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            "Controlled.Heuristic",
        )

        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            self.service.inspect(self.upload)

        self.assertTrue(
            caught.exception.requires_incident
        )

    def test_scanner_error_rejected_without_incident(self):
        self.backend.verdict = ScannerVerdict(
            ScanStatus.ERROR,
            "SCANNER_REPORTED_ERROR",
        )

        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            self.service.inspect(self.upload)

        self.assertFalse(
            caught.exception.requires_incident
        )

    def test_unavailable_scanner_rejected(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerUnavailableError(),
        ):
            with self.assertRaises(
                UploadRejectedError
            ) as caught:
                self.service.inspect(self.upload)

        self.assertEqual(
            caught.exception.result.reason_code,
            "SCANNER_UNAVAILABLE",
        )

    def test_empty_upload_rejected(self):
        upload = SimpleUploadedFile(
            "empty.txt",
            b"",
        )

        self.addCleanup(upload.close)

        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            self.service.inspect(upload)

        self.assertFalse(
            caught.exception.requires_incident
        )

        self.assertEqual(self.backend.calls, 0)

    def test_oversized_upload_rejected(self):
        backend = ControlledBackend(
            limits=ScannerLimits(
                max_file_bytes=4,
            )
        )

        service = UploadEnforcementService(
            UploadScanningService(backend)
        )

        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            service.inspect(self.upload)

        self.assertEqual(
            caught.exception.result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.assertEqual(backend.calls, 0)

    def test_exact_size_limit_accepted(self):
        backend = ControlledBackend(
            limits=ScannerLimits(
                max_file_bytes=len(self.content),
            )
        )

        service = UploadEnforcementService(
            UploadScanningService(backend)
        )

        verified = service.inspect(self.upload)

        self.assertEqual(
            verified.content,
            self.content,
        )

    def test_non_upload_object_rejected(self):
        with self.assertRaises(UploadRejectedError):
            self.service.inspect(b"invalid")

    def test_closed_upload_rejected(self):
        self.upload.close()

        with self.assertRaises(UploadRejectedError):
            self.service.inspect(self.upload)

    def test_fingerprint_mismatch_rejected(self):
        result = ScanResult(
            status=ScanStatus.CLEAN,
            backend="controlled",
            reason_code="SCAN_CLEAN",
            sha256="0" * 64,
            size_bytes=len(self.content),
        )

        with patch.object(
            self.scanner,
            "scan",
            return_value=result,
        ):
            with self.assertRaises(
                UploadRejectedError
            ) as caught:
                self.service.inspect(self.upload)

        self.assertEqual(
            caught.exception.result.reason_code,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

    def test_size_mismatch_rejected(self):
        result = ScanResult(
            status=ScanStatus.CLEAN,
            backend="controlled",
            reason_code="SCAN_CLEAN",
            sha256=hashlib.sha256(
                self.content
            ).hexdigest(),
            size_bytes=1,
        )

        with patch.object(
            self.scanner,
            "scan",
            return_value=result,
        ):
            with self.assertRaises(
                UploadRejectedError
            ):
                self.service.inspect(self.upload)

    def test_invalid_scan_result_rejected(self):
        with patch.object(
            self.scanner,
            "scan",
            return_value=None,
        ):
            with self.assertRaises(
                UploadRejectedError
            ):
                self.service.inspect(self.upload)

    def test_nonclean_verified_upload_prohibited(self):
        result = ScanResult(
            status=ScanStatus.ERROR,
            backend="controlled",
            reason_code="SCANNER_UNAVAILABLE",
        )

        with self.assertRaises(ValueError):
            VerifiedUpload(
                self.content,
                result,
                "resource.txt",
            )

    def test_forged_fingerprint_prohibited(self):
        result = ScanResult(
            status=ScanStatus.CLEAN,
            backend="controlled",
            reason_code="SCAN_CLEAN",
            sha256="0" * 64,
            size_bytes=len(self.content),
        )

        with self.assertRaises(ValueError):
            VerifiedUpload(
                self.content,
                result,
                "resource.txt",
            )

    def test_missing_configuration_fails_closed(self):
        with self.assertRaises(
            UploadRejectedError
        ) as caught:
            enforce_upload(
                self.upload,
                environment={},
            )

        self.assertEqual(
            caught.exception.result.reason_code,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.assertFalse(
            caught.exception.requires_incident
        )

    def test_production_local_fallback_prohibited(self):
        with self.assertRaises(
            UploadRejectedError
        ):
            enforce_upload(
                self.upload,
                environment={
                    "UPLOAD_SECURITY_MODE": "production",
                    "UPLOAD_SECURITY_PROVIDER": "clamav",
                    "UPLOAD_SECURITY_HOST": "127.0.0.1",
                },
            )

    def test_disabled_scanner_prohibited(self):
        with self.assertRaises(
            UploadRejectedError
        ):
            enforce_upload(
                self.upload,
                environment={
                    "UPLOAD_SECURITY_MODE": "development",
                    "UPLOAD_SECURITY_PROVIDER": "disabled",
                },
            )

    def test_invalid_scanning_service_rejected(self):
        with self.assertRaises(TypeError):
            UploadEnforcementService(None)