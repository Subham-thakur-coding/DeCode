"""Unit tests for provider-independent scanner contracts."""

from dataclasses import FrozenInstanceError
from io import BytesIO

from django.test import SimpleTestCase

from security.backends.base import (
    BaseScannerBackend,
    DEFAULT_CHUNK_BYTES,
    MAX_CHUNK_BYTES,
    MAX_SUPPORTED_FILE_BYTES,
    ScannerHealth,
    ScannerLimits,
    ScannerVerdict,
)
from security.results import ScanStatus


class ContractTestBackend(BaseScannerBackend):
    """Test-only implementation of the abstract backend contract."""

    @property
    def name(self):
        return "contract-test"

    def scan(self, stream):
        stream.read()

        return ScannerVerdict(
            status=ScanStatus.CLEAN,
            reason_code="TEST_CLEAN",
        )

    def healthcheck(self):
        return ScannerHealth(
            available=True,
            reason_code="TEST_READY",
            version="test-1",
        )


class ScannerLimitsTests(SimpleTestCase):
    def test_default_limits(self):
        limits = ScannerLimits()

        self.assertEqual(
            limits.max_file_bytes,
            MAX_SUPPORTED_FILE_BYTES,
        )
        self.assertEqual(limits.chunk_bytes, DEFAULT_CHUNK_BYTES)
        self.assertEqual(limits.connect_timeout, 3.0)
        self.assertEqual(limits.scan_timeout, 40.0)

    def test_custom_limits(self):
        limits = ScannerLimits(
            max_file_bytes=1024,
            chunk_bytes=128,
            connect_timeout=1.0,
            scan_timeout=5.0,
        )

        self.assertEqual(limits.max_file_bytes, 1024)
        self.assertEqual(limits.chunk_bytes, 128)

    def test_invalid_file_sizes(self):
        for value in (
            0,
            -1,
            True,
            1.5,
            MAX_SUPPORTED_FILE_BYTES + 1,
        ):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    ScannerLimits(max_file_bytes=value)

    def test_invalid_chunk_sizes(self):
        for value in (
            0,
            -1,
            True,
            1.5,
            MAX_CHUNK_BYTES + 1,
        ):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    ScannerLimits(chunk_bytes=value)

    def test_invalid_connection_timeouts(self):
        for value in (
            0,
            -1,
            True,
            "3",
            float("nan"),
            float("inf"),
            31,
        ):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    ScannerLimits(connect_timeout=value)

    def test_invalid_scan_timeouts(self):
        for value in (
            0,
            -1,
            True,
            "40",
            float("nan"),
            float("inf"),
            121,
        ):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    ScannerLimits(scan_timeout=value)

    def test_connection_timeout_cannot_exceed_scan_timeout(self):
        with self.assertRaises(ValueError):
            ScannerLimits(
                connect_timeout=10,
                scan_timeout=5,
            )

    def test_limits_are_immutable(self):
        limits = ScannerLimits()

        with self.assertRaises(FrozenInstanceError):
            limits.chunk_bytes = 128


class ScannerVerdictTests(SimpleTestCase):
    def test_clean_verdict(self):
        result = ScannerVerdict(
            ScanStatus.CLEAN,
            "SCAN_CLEAN",
        )

        self.assertTrue(result.is_clean)
        self.assertFalse(result.is_blocked)

    def test_infected_verdict(self):
        result = ScannerVerdict(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test",
        )

        self.assertFalse(result.is_clean)
        self.assertTrue(result.is_blocked)

    def test_suspicious_verdict(self):
        result = ScannerVerdict(
            ScanStatus.SUSPICIOUS,
            "SCAN_LIMIT_EXCEEDED",
        )

        self.assertTrue(result.is_blocked)

    def test_error_verdict(self):
        result = ScannerVerdict(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        self.assertTrue(result.is_blocked)

    def test_invalid_status(self):
        with self.assertRaises(TypeError):
            ScannerVerdict("CLEAN", "SCAN_CLEAN")

    def test_invalid_reason_codes(self):
        for value in ("", "bad reason", "lowercase", "A" * 65):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ScannerVerdict(ScanStatus.ERROR, value)

    def test_invalid_signature(self):
        for value in ("bad\nsignature", "a" * 256):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ScannerVerdict(
                        ScanStatus.INFECTED,
                        "MALWARE_DETECTED",
                        value,
                    )

    def test_infected_verdict_requires_signature(self):
        with self.assertRaises(ValueError):
            ScannerVerdict(
                ScanStatus.INFECTED,
                "MALWARE_DETECTED",
            )

    def test_clean_verdict_rejects_signature(self):
        with self.assertRaises(ValueError):
            ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
                "Unexpected.Signature",
            )

    def test_verdict_is_immutable(self):
        verdict = ScannerVerdict(
            ScanStatus.CLEAN,
            "SCAN_CLEAN",
        )

        with self.assertRaises(FrozenInstanceError):
            verdict.status = ScanStatus.ERROR


class ScannerHealthTests(SimpleTestCase):
    def test_available_scanner(self):
        result = ScannerHealth(
            True,
            "SCANNER_READY",
            "ClamAV test",
        )

        self.assertTrue(result.available)

    def test_unavailable_scanner(self):
        result = ScannerHealth(
            False,
            "SCANNER_UNAVAILABLE",
        )

        self.assertFalse(result.available)

    def test_invalid_availability(self):
        with self.assertRaises(TypeError):
            ScannerHealth(1, "SCANNER_READY")

    def test_invalid_version(self):
        for value in ("bad\nversion", "a" * 256):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ScannerHealth(
                        True,
                        "SCANNER_READY",
                        value,
                    )

    def test_health_is_immutable(self):
        health = ScannerHealth(
            True,
            "SCANNER_READY",
        )

        with self.assertRaises(FrozenInstanceError):
            health.available = False


class BaseScannerBackendTests(SimpleTestCase):
    def test_abstract_backend_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            BaseScannerBackend()

    def test_default_backend_limits(self):
        backend = ContractTestBackend()

        self.assertIsInstance(
            backend.limits,
            ScannerLimits,
        )

    def test_custom_backend_limits(self):
        limits = ScannerLimits(max_file_bytes=1024)
        backend = ContractTestBackend(limits)

        self.assertIs(backend.limits, limits)

    def test_invalid_backend_limits(self):
        with self.assertRaises(TypeError):
            ContractTestBackend({})

    def test_backend_scan_contract(self):
        backend = ContractTestBackend()
        stream = BytesIO(b"Harmless test content")

        result = backend.scan(stream)

        self.assertIsInstance(result, ScannerVerdict)
        self.assertTrue(result.is_clean)
        self.assertFalse(stream.closed)

    def test_backend_health_contract(self):
        backend = ContractTestBackend()
        result = backend.healthcheck()

        self.assertIsInstance(result, ScannerHealth)
        self.assertTrue(result.available)

    def test_backend_name(self):
        self.assertEqual(
            ContractTestBackend().name,
            "contract-test",
        )
