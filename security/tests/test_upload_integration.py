"""Integration tests for Django uploaded files and scanner policy."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from django.core.files.uploadedfile import (
    SimpleUploadedFile,
    TemporaryUploadedFile,
)
from django.test import SimpleTestCase

from security.backends.base import ScannerVerdict
from security.exceptions import ScannerConfigurationError
from security.factory import create_scanning_service
from security.results import ScanStatus

from django.test import override_settings as runtime_test_settings


@runtime_test_settings(DEBUG=True)
class UploadIntegrationTests(SimpleTestCase):

    def setUp(self):
        self.environment = {
            "UPLOAD_SECURITY_MODE": "development",
            "UPLOAD_SECURITY_PROVIDER": "clamav",
            "UPLOAD_SECURITY_HOST": "127.0.0.1",
            "UPLOAD_SECURITY_PORT": "3310",
        }

        self.service = create_scanning_service(
            self.environment
        )

        self.payload = b"DeCode harmless upload integration test."

    def clean_verdict(self, stream):
        stream.read()

        return ScannerVerdict(
            ScanStatus.CLEAN,
            "SCAN_CLEAN",
        )

    def memory_upload(self, payload=None):
        if payload is None:
            payload = self.payload

        return SimpleUploadedFile(
            "integration.txt",
            payload,
            content_type="text/plain",
        )

    def test_memory_uploaded_file(self):
        with self.memory_upload() as upload:
            with patch.object(
                self.service.backend,
                "scan",
                side_effect=self.clean_verdict,
            ):
                result = self.service.scan(upload)

            self.assertTrue(result.is_clean)
            self.assertEqual(
                result.size_bytes,
                len(self.payload),
            )
            self.assertFalse(upload.closed)

    def test_temporary_uploaded_file(self):
        with TemporaryUploadedFile(
            "integration.txt",
            "text/plain",
            len(self.payload),
            None,
        ) as upload:
            upload.write(self.payload)
            upload.seek(3)

            with patch.object(
                self.service.backend,
                "scan",
                side_effect=self.clean_verdict,
            ):
                result = self.service.scan(upload)

            self.assertTrue(result.is_clean)
            self.assertEqual(upload.tell(), 3)
            self.assertFalse(upload.closed)

            upload.seek(0)

            self.assertEqual(
                upload.read(),
                self.payload,
            )

    def test_memory_and_disk_fingerprints_match(self):
        with self.memory_upload() as memory_upload:
            with TemporaryUploadedFile(
                "integration.txt",
                "text/plain",
                len(self.payload),
                None,
            ) as disk_upload:
                disk_upload.write(self.payload)
                disk_upload.seek(0)

                with patch.object(
                    self.service.backend,
                    "scan",
                    side_effect=self.clean_verdict,
                ):
                    memory_result = self.service.scan(
                        memory_upload
                    )

                    disk_result = self.service.scan(
                        disk_upload
                    )

        expected = hashlib.sha256(
            self.payload
        ).hexdigest()

        self.assertEqual(
            memory_result.sha256,
            expected,
        )

        self.assertEqual(
            disk_result.sha256,
            expected,
        )

    def test_upload_metadata_unchanged(self):
        with self.memory_upload() as upload:
            metadata = (
                upload.name,
                upload.content_type,
                upload.size,
            )

            with patch.object(
                self.service.backend,
                "scan",
                side_effect=self.clean_verdict,
            ):
                result = self.service.scan(upload)

            self.assertTrue(result.is_clean)

            self.assertEqual(
                (
                    upload.name,
                    upload.content_type,
                    upload.size,
                ),
                metadata,
            )

    def test_infected_upload_blocked(self):
        with self.memory_upload() as upload:
            with patch.object(
                self.service.backend,
                "scan",
                return_value=ScannerVerdict(
                    ScanStatus.INFECTED,
                    "MALWARE_DETECTED",
                    "Controlled.Test",
                ),
            ):
                result = self.service.scan(upload)

        self.assertTrue(result.is_blocked)
        self.assertTrue(result.requires_incident)

    def test_suspicious_upload_blocked(self):
        with self.memory_upload() as upload:
            with patch.object(
                self.service.backend,
                "scan",
                return_value=ScannerVerdict(
                    ScanStatus.SUSPICIOUS,
                    "SUSPICIOUS_CONTENT",
                    "Heuristics.Controlled.Test",
                ),
            ):
                result = self.service.scan(upload)

        self.assertTrue(result.is_blocked)
        self.assertTrue(result.requires_incident)

    def test_scanner_error_blocks_without_incident(self):
        with self.memory_upload() as upload:
            with patch.object(
                self.service.backend,
                "scan",
                return_value=ScannerVerdict(
                    ScanStatus.ERROR,
                    "SCANNER_REPORTED_ERROR",
                ),
            ):
                result = self.service.scan(upload)

        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)
        self.assertTrue(result.is_operational_error)

    def test_scanner_connection_failure(self):
        with self.memory_upload() as upload:
            with patch(
                "socket.create_connection",
                side_effect=ConnectionRefusedError(),
            ):
                result = self.service.scan(upload)

        self.assertEqual(
            result.status,
            ScanStatus.ERROR,
        )

        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)

    def test_empty_upload_rejected(self):
        with self.memory_upload(b"") as upload:
            with patch.object(
                self.service.backend,
                "scan",
            ) as scanner:
                result = self.service.scan(upload)

        scanner.assert_not_called()

        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)

    def test_actual_bytes_override_declared_size(self):
        service = create_scanning_service({
            **self.environment,
            "UPLOAD_SECURITY_MAX_FILE_BYTES": "16",
        })

        with self.memory_upload(b"x" * 17) as upload:
            upload.size = 1

            with patch.object(
                service.backend,
                "scan",
            ) as scanner:
                result = service.scan(upload)

        scanner.assert_not_called()

        self.assertEqual(
            result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.assertTrue(result.is_blocked)

    def test_exact_maximum_upload_size(self):
        maximum = self.service.backend.limits.max_file_bytes
        payload = b"x" * maximum

        with self.memory_upload(payload) as upload:
            with patch.object(
                self.service.backend,
                "scan",
                side_effect=self.clean_verdict,
            ):
                result = self.service.scan(upload)

        self.assertTrue(result.is_clean)
        self.assertEqual(result.size_bytes, maximum)

    def test_maximum_upload_size_plus_one(self):
        maximum = self.service.backend.limits.max_file_bytes

        with self.memory_upload(
            b"x" * (maximum + 1)
        ) as upload:
            with patch.object(
                self.service.backend,
                "scan",
            ) as scanner:
                result = self.service.scan(upload)

        scanner.assert_not_called()

        self.assertTrue(result.is_blocked)

        self.assertEqual(
            result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

    def test_repeated_scan_has_same_fingerprint(self):
        with self.memory_upload() as upload:
            with patch.object(
                self.service.backend,
                "scan",
                side_effect=self.clean_verdict,
            ):
                first = self.service.scan(upload)
                second = self.service.scan(upload)

        self.assertTrue(first.is_clean)
        self.assertTrue(second.is_clean)

        self.assertEqual(
            first.sha256,
            second.sha256,
        )

    def test_concurrent_uploads_are_independent(self):
        payloads = [
            f"DeCode independent upload {index}".encode()
            for index in range(8)
        ]

        def scan(payload):
            with self.memory_upload(payload) as upload:
                return self.service.scan(upload)

        with patch.object(
            self.service.backend,
            "scan",
            side_effect=self.clean_verdict,
        ):
            with ThreadPoolExecutor(
                max_workers=2
            ) as executor:
                results = list(
                    executor.map(scan, payloads)
                )

        for payload, result in zip(
            payloads,
            results,
            strict=True,
        ):
            self.assertTrue(result.is_clean)

            self.assertEqual(
                result.sha256,
                hashlib.sha256(payload).hexdigest(),
            )

    def test_production_local_fallback_prohibited(self):
        with self.assertRaises(
            ScannerConfigurationError
        ):
            create_scanning_service({
                **self.environment,
                "UPLOAD_SECURITY_MODE": "production",
            })

    def test_remote_plaintext_transport_prohibited(self):
        with self.assertRaises(
            ScannerConfigurationError
        ):
            create_scanning_service({
                **self.environment,
                "UPLOAD_SECURITY_HOST": "192.168.1.10",
            })

    def test_disabled_scanner_prohibited(self):
        with self.assertRaises(
            ScannerConfigurationError
        ):
            create_scanning_service({
                **self.environment,
                "UPLOAD_SECURITY_PROVIDER": "disabled",
            })

    def test_missing_configuration_prohibited(self):
        with self.assertRaises(
            ScannerConfigurationError
        ):
            create_scanning_service({})