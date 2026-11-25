"""ClamAV backend tests without external scanner dependencies."""

from io import BytesIO
import struct
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from security.backends.base import ScannerLimits
from security.backends.clamav import ClamAVBackend
from security.exceptions import (
    ScannerConfigurationError,
    ScannerProtocolError,
    ScannerTimeoutError,
    ScannerUnavailableError,
    UploadInspectionError,
    UploadLimitExceededError,
)
from security.results import ScanStatus


class ClamAVBackendTests(SimpleTestCase):

    def setUp(self):
        self.backend = ClamAVBackend()
        self.connection = MagicMock()

        self.connection.__enter__.return_value = (
            self.connection
        )

        patcher = patch(
            "security.backends.clamav.socket.create_connection",
            return_value=self.connection,
        )

        self.connect = patcher.start()
        self.addCleanup(patcher.stop)

    def respond(self, *responses):
        self.connection.recv.side_effect = responses

    def test_backend_name(self):
        self.assertEqual(self.backend.name, "clamav")

    def test_remote_host_rejected(self):
        for host in (
            "0.0.0.0",
            "192.168.1.1",
            "scanner.example.com",
        ):
            with self.subTest(host=host):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    ClamAVBackend(host=host)

    def test_invalid_ports(self):
        for port in (0, -1, 65536, True, "3310"):
            with self.subTest(port=port):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    ClamAVBackend(port=port)

    def test_clean_stream(self):
        self.respond(b"stream: OK\x00")

        stream = BytesIO(b"hello")
        verdict = self.backend.scan(stream)

        self.assertEqual(verdict.status, ScanStatus.CLEAN)
        self.assertFalse(stream.closed)

        sent = [
            call.args[0]
            for call in self.connection.sendall.call_args_list
        ]

        self.assertEqual(
            sent,
            [
                b"zINSTREAM\x00",
                struct.pack("!I", 5) + b"hello",
                struct.pack("!I", 0),
            ],
        )

    def test_infected_verdict(self):
        self.respond(
            b"stream: Controlled.Test FOUND\x00"
        )

        verdict = self.backend.scan(BytesIO(b"test"))

        self.assertEqual(
            verdict.status,
            ScanStatus.INFECTED,
        )
        self.assertEqual(
            verdict.signature,
            "Controlled.Test",
        )

    def test_suspicious_heuristic(self):
        self.respond(
            b"stream: Heuristics.Limits.Exceeded FOUND\x00"
        )

        verdict = self.backend.scan(BytesIO(b"test"))

        self.assertEqual(
            verdict.status,
            ScanStatus.SUSPICIOUS,
        )

    def test_potentially_unwanted_application(self):
        self.respond(
            b"stream: PUA.Controlled.Test FOUND\x00"
        )

        verdict = self.backend.scan(BytesIO(b"test"))

        self.assertEqual(
            verdict.status,
            ScanStatus.SUSPICIOUS,
        )

    def test_scanner_error(self):
        self.respond(
            b"stream: Internal failure ERROR\x00"
        )

        verdict = self.backend.scan(BytesIO(b"test"))

        self.assertEqual(verdict.status, ScanStatus.ERROR)
        self.assertTrue(verdict.is_blocked)

    def test_unknown_response_rejected(self):
        self.respond(b"unexpected\x00")

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_incomplete_response_rejected(self):
        self.respond(b"stream: OK", b"")

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_fragmented_response(self):
        self.respond(b"stream: ", b"OK", b"\x00")

        verdict = self.backend.scan(BytesIO(b"test"))

        self.assertTrue(verdict.is_clean)

    def test_invalid_encoding_rejected(self):
        self.respond(b"\xff\x00")

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_oversized_response_rejected(self):
        self.respond(
            b"a" * 1024,
            b"a" * 1024,
            b"a" * 1024,
            b"a" * 1024,
        )

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_trailing_response_data_rejected(self):
        self.respond(b"stream: OK\x00unexpected")

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_invalid_signature_rejected(self):
        self.respond(
            b"stream: Invalid\nSignature FOUND\x00"
        )

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_empty_signature_rejected(self):
        self.respond(b"stream:  FOUND\x00")

        with self.assertRaises(ScannerProtocolError):
            self.backend.scan(BytesIO(b"test"))

    def test_connection_failure(self):
        self.connect.side_effect = ConnectionRefusedError()

        with self.assertRaises(ScannerUnavailableError):
            self.backend.scan(BytesIO(b"test"))

    def test_connection_timeout(self):
        self.connect.side_effect = TimeoutError()

        with self.assertRaises(ScannerTimeoutError):
            self.backend.scan(BytesIO(b"test"))

    def test_response_timeout(self):
        self.connection.recv.side_effect = TimeoutError()

        with self.assertRaises(ScannerTimeoutError):
            self.backend.scan(BytesIO(b"test"))

    def test_empty_stream_rejected(self):
        with self.assertRaises(UploadInspectionError):
            self.backend.scan(BytesIO())

    def test_nonbinary_stream_rejected(self):
        stream = MagicMock()
        stream.read.return_value = "not bytes"

        with self.assertRaises(UploadInspectionError):
            self.backend.scan(stream)

    def test_stream_read_failure(self):
        stream = MagicMock()
        stream.read.side_effect = OSError()

        with self.assertRaises(UploadInspectionError):
            self.backend.scan(stream)

    def test_oversized_upload_rejected(self):
        backend = ClamAVBackend(
            ScannerLimits(
                max_file_bytes=4,
                chunk_bytes=2,
            )
        )

        with self.assertRaises(UploadLimitExceededError):
            backend.scan(BytesIO(b"12345"))

        self.connection.recv.assert_not_called()

    def test_exact_upload_limit_accepted(self):
        backend = ClamAVBackend(
            ScannerLimits(
                max_file_bytes=4,
                chunk_bytes=2,
            )
        )

        self.respond(b"stream: OK\x00")

        verdict = backend.scan(BytesIO(b"1234"))

        self.assertTrue(verdict.is_clean)

    def test_healthcheck_available(self):
        self.respond(
            b"PONG\x00",
            b"ClamAV 1.5.5\x00",
        )

        health = self.backend.healthcheck()

        self.assertTrue(health.available)
        self.assertEqual(health.version, "ClamAV 1.5.5")

    def test_healthcheck_invalid_ping(self):
        self.respond(b"unexpected\x00")

        self.assertFalse(
            self.backend.healthcheck().available
        )

    def test_healthcheck_invalid_version(self):
        self.respond(
            b"PONG\x00",
            b"unexpected\x00",
        )

        self.assertFalse(
            self.backend.healthcheck().available
        )

    def test_healthcheck_connection_failure(self):
        self.connect.side_effect = ConnectionRefusedError()

        self.assertFalse(
            self.backend.healthcheck().available
        )

    def test_healthcheck_timeout(self):
        self.connect.side_effect = TimeoutError()

        health = self.backend.healthcheck()

        self.assertFalse(health.available)
        self.assertEqual(
            health.reason_code,
            "SCANNER_TIMEOUT",
        )