"""Tests for centralized upload inspection and fail-closed policy."""

import hashlib
from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase

from security.backends.base import (
    BaseScannerBackend,
    ScannerHealth,
    ScannerLimits,
    ScannerVerdict,
)
from security.exceptions import (
    ScannerConfigurationError,
    ScannerProtocolError,
    ScannerTimeoutError,
    ScannerUnavailableError,
)
from security.results import ScanStatus
from security.services import UploadScanningService


class ControlledBackend(BaseScannerBackend):

    @property
    def name(self):
        return "controlled-test"

    def scan(self, stream):
        stream.read()

        return ScannerVerdict(
            ScanStatus.CLEAN,
            "SCAN_CLEAN",
        )

    def healthcheck(self):
        return ScannerHealth(
            True,
            "SCANNER_READY",
            "controlled-test",
        )


class NonBinaryStream(BytesIO):

    def read(self, size=-1):
        return "invalid binary data"


class BrokenReadStream(BytesIO):

    def read(self, size=-1):
        raise OSError("Controlled read failure")


class BrokenRestoreStream(BytesIO):

    def seek(self, position, whence=0):
        if position == 2:
            raise OSError("Controlled restore failure")

        return super().seek(position, whence)


class UploadScanningServiceTests(SimpleTestCase):

    def setUp(self):
        self.backend = ControlledBackend()
        self.service = UploadScanningService(self.backend)
        self.payload = b"DeCode harmless security test"

    def test_invalid_backend_rejected(self):
        with self.assertRaises(TypeError):
            UploadScanningService(object())

    def test_backend_property(self):
        self.assertIs(self.service.backend, self.backend)

    def test_clean_upload(self):
        result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_clean)
        self.assertFalse(result.is_blocked)
        self.assertEqual(result.reason_code, "SCAN_CLEAN")

    def test_sha256_fingerprint(self):
        result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.sha256,
            hashlib.sha256(self.payload).hexdigest(),
        )

    def test_actual_file_size(self):
        result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.size_bytes,
            len(self.payload),
        )

    def test_backend_identifier(self):
        result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.backend,
            "controlled-test",
        )

    def test_scan_duration(self):
        result = self.service.scan(BytesIO(self.payload))

        self.assertGreaterEqual(result.duration_ms, 0)

    def test_original_position_restored(self):
        stream = BytesIO(self.payload)
        stream.seek(5)

        result = self.service.scan(stream)

        self.assertTrue(result.is_clean)
        self.assertEqual(stream.tell(), 5)

    def test_complete_file_scanned_from_start(self):
        stream = BytesIO(self.payload)
        stream.seek(8)

        def inspect(snapshot):
            self.assertEqual(snapshot.read(), self.payload)

            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            result = self.service.scan(stream)

        self.assertTrue(result.is_clean)
        self.assertEqual(stream.tell(), 8)

    def test_original_stream_remains_open(self):
        stream = BytesIO(self.payload)

        self.service.scan(stream)

        self.assertFalse(stream.closed)

    def test_original_content_unchanged(self):
        stream = BytesIO(self.payload)

        self.service.scan(stream)

        self.assertEqual(stream.getvalue(), self.payload)

    def test_scanner_receives_independent_snapshot(self):
        stream = BytesIO(self.payload)

        def inspect(snapshot):
            self.assertIsNot(snapshot, stream)
            snapshot.read()

            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            result = self.service.scan(stream)

        self.assertTrue(result.is_clean)

    def test_infected_upload_requires_incident(self):
        def inspect(snapshot):
            snapshot.read()

            return ScannerVerdict(
                ScanStatus.INFECTED,
                "MALWARE_DETECTED",
                "Controlled.Test",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)
        self.assertTrue(result.requires_incident)
        self.assertEqual(
            result.signature,
            "Controlled.Test",
        )

    def test_suspicious_upload_requires_incident(self):
        with patch.object(
            self.backend,
            "scan",
            return_value=ScannerVerdict(
                ScanStatus.SUSPICIOUS,
                "SUSPICIOUS_CONTENT",
                "Heuristics.Controlled.Test",
            ),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)
        self.assertTrue(result.requires_incident)

    def test_scanner_error_does_not_create_incident(self):
        with patch.object(
            self.backend,
            "scan",
            return_value=ScannerVerdict(
                ScanStatus.ERROR,
                "SCANNER_REPORTED_ERROR",
            ),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)
        self.assertTrue(result.is_operational_error)
        self.assertFalse(result.requires_incident)

    def test_scanner_unavailable(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerUnavailableError(),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)
        self.assertEqual(
            result.reason_code,
            "SCANNER_UNAVAILABLE",
        )

    def test_scanner_timeout(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerTimeoutError(),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.reason_code,
            "SCANNER_TIMEOUT",
        )
        self.assertTrue(result.is_blocked)

    def test_scanner_protocol_failure(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerProtocolError(),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.reason_code,
            "SCANNER_PROTOCOL_ERROR",
        )

    def test_scanner_configuration_failure(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerConfigurationError(),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.reason_code,
            "SCANNER_CONFIGURATION_ERROR",
        )

    def test_unexpected_scanner_exception(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=RuntimeError("Controlled failure"),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.reason_code,
            "SCAN_INTERNAL_ERROR",
        )
        self.assertTrue(result.is_blocked)

    def test_invalid_verdict_rejected(self):
        with patch.object(
            self.backend,
            "scan",
            return_value=True,
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.reason_code,
            "SCANNER_PROTOCOL_ERROR",
        )

    def test_partial_clean_scan_rejected(self):
        def inspect(snapshot):
            snapshot.read(1)

            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)
        self.assertEqual(
            result.reason_code,
            "SCANNER_PROTOCOL_ERROR",
        )

    def test_scanner_closing_snapshot_rejected(self):
        def inspect(snapshot):
            snapshot.close()

            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertTrue(result.is_blocked)

    def test_empty_upload_rejected_before_scanning(self):
        with patch.object(self.backend, "scan") as scanner:
            result = self.service.scan(BytesIO())

        scanner.assert_not_called()
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)

    def test_oversized_upload_rejected_before_scanning(self):
        backend = ControlledBackend(
            ScannerLimits(
                max_file_bytes=4,
                chunk_bytes=2,
            )
        )

        service = UploadScanningService(backend)
        stream = BytesIO(b"12345")
        stream.seek(2)

        with patch.object(backend, "scan") as scanner:
            result = service.scan(stream)

        scanner.assert_not_called()

        self.assertEqual(
            result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)
        self.assertEqual(stream.tell(), 2)

    def test_exact_size_limit_accepted(self):
        backend = ControlledBackend(
            ScannerLimits(
                max_file_bytes=4,
                chunk_bytes=2,
            )
        )

        service = UploadScanningService(backend)
        result = service.scan(BytesIO(b"1234"))

        self.assertTrue(result.is_clean)
        self.assertEqual(result.size_bytes, 4)

    def test_nonbinary_upload_rejected(self):
        result = self.service.scan(
            NonBinaryStream(self.payload)
        )

        self.assertTrue(result.is_blocked)
        self.assertEqual(
            result.reason_code,
            "UPLOAD_INSPECTION_FAILED",
        )

    def test_stream_read_failure_rejected(self):
        result = self.service.scan(
            BrokenReadStream(self.payload)
        )

        self.assertTrue(result.is_blocked)

    def test_closed_stream_rejected(self):
        stream = BytesIO(self.payload)
        stream.close()

        result = self.service.scan(stream)

        self.assertTrue(result.is_blocked)

    def test_position_restore_failure_rejected(self):
        stream = BrokenRestoreStream(self.payload)

        BytesIO.seek(stream, 2)

        with patch.object(self.backend, "scan") as scanner:
            result = self.service.scan(stream)

        scanner.assert_not_called()
        self.assertTrue(result.is_blocked)

    def test_fingerprint_preserved_on_scanner_failure(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerUnavailableError(),
        ):
            result = self.service.scan(BytesIO(self.payload))

        self.assertEqual(
            result.sha256,
            hashlib.sha256(self.payload).hexdigest(),
        )

    def test_stream_position_preserved_on_scanner_failure(self):
        stream = BytesIO(self.payload)
        stream.seek(3)

        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerTimeoutError(),
        ):
            result = self.service.scan(stream)

        self.assertTrue(result.is_blocked)
        self.assertEqual(stream.tell(), 3)
        self.assertFalse(stream.closed)

    def test_operational_error_logging(self):
        with patch.object(
            self.backend,
            "scan",
            side_effect=ScannerUnavailableError(),
        ):
            with self.assertLogs(
                "security.services",
                level="WARNING",
            ) as captured:
                self.service.scan(BytesIO(self.payload))

        output = " ".join(captured.output)

        self.assertIn("SCANNER_UNAVAILABLE", output)
        self.assertNotIn(
            self.payload.decode(),
            output,
        )

    def test_snapshot_closed_after_scanning(self):
        snapshots = []

        def inspect(snapshot):
            snapshots.append(snapshot)
            snapshot.read()

            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        with patch.object(
            self.backend,
            "scan",
            side_effect=inspect,
        ):
            self.service.scan(BytesIO(self.payload))

        self.assertTrue(snapshots[0].closed)