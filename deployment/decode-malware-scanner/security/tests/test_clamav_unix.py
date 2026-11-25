"""Unix socket transport tests for the ClamAV backend."""

import socket
import unittest

from io import BytesIO
from unittest.mock import MagicMock, patch

from security.backends.clamav import ClamAVBackend
from security.exceptions import (
    ScannerConfigurationError,
    ScannerUnavailableError,
    ScannerTimeoutError,
)
from security.results import ScanStatus


SOCKET_PATH = "/var/run/clamav/clamd.ctl"


@unittest.skipUnless(
    hasattr(socket, "AF_UNIX"),
    "Unix socket support required.",
)
class ClamAVUnixSocketTests(unittest.TestCase):

    def setUp(self):
        self.backend = ClamAVBackend(
            unix_socket=SOCKET_PATH,
        )

    def connection(self, response):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.recv.return_value = response
        return connection

    def test_clean_scan(self):
        connection = self.connection(
            b"stream: OK\x00"
        )

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ) as factory:

            stream = BytesIO(b"Harmless test")
            result = self.backend.scan(stream)

        self.assertEqual(result.status, ScanStatus.CLEAN)
        self.assertEqual(stream.tell(), 13)

        factory.assert_called_once_with(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        )

        connection.connect.assert_called_once_with(
            SOCKET_PATH
        )

    def test_infected_scan(self):
        connection = self.connection(
            b"stream: Controlled.Test FOUND\x00"
        )

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ):
            result = self.backend.scan(
                BytesIO(b"Controlled test")
            )

        self.assertEqual(
            result.status,
            ScanStatus.INFECTED,
        )

    def test_suspicious_scan(self):
        connection = self.connection(
            b"stream: Heuristics.Encrypted.Zip FOUND\x00"
        )

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ):
            result = self.backend.scan(
                BytesIO(b"Controlled test")
            )

        self.assertEqual(
            result.status,
            ScanStatus.SUSPICIOUS,
        )

    def test_connection_failure(self):
        connection = MagicMock()

        connection.connect.side_effect = (
            ConnectionRefusedError()
        )

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ):
            with self.assertRaises(
                ScannerUnavailableError
            ):
                self.backend.scan(BytesIO(b"test"))

        connection.close.assert_called_once()

    def test_connection_timeout(self):
        connection = MagicMock()
        connection.connect.side_effect = TimeoutError()

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ):
            with self.assertRaises(
                ScannerTimeoutError
            ):
                self.backend.scan(BytesIO(b"test"))

        connection.close.assert_called_once()

    def test_healthcheck(self):
        ping = self.connection(b"PONG\x00")

        version = self.connection(
            b"ClamAV controlled-test\x00"
        )

        with patch(
            "security.backends.clamav.socket.socket",
            side_effect=[ping, version],
        ):
            health = self.backend.healthcheck()

        self.assertTrue(health.available)

    def test_disabled_version_blocks_health(self):
        ping = self.connection(b"PONG\x00")

        version = self.connection(
            b"COMMAND UNAVAILABLE\x00"
        )

        with patch(
            "security.backends.clamav.socket.socket",
            side_effect=[ping, version],
        ):
            health = self.backend.healthcheck()

        self.assertFalse(health.available)

    def test_invalid_socket_path(self):
        with self.assertRaises(
            ScannerConfigurationError
        ):
            ClamAVBackend(
                unix_socket="/tmp/untrusted.sock"
            )

    def test_no_tcp_fallback(self):
        connection = MagicMock()

        connection.connect.side_effect = (
            FileNotFoundError()
        )

        with patch(
            "security.backends.clamav.socket.socket",
            return_value=connection,
        ), patch(
            "security.backends.clamav.socket.create_connection"
        ) as tcp:

            with self.assertRaises(
                ScannerUnavailableError
            ):
                self.backend.scan(BytesIO(b"test"))

        tcp.assert_not_called()

    def test_tcp_compatibility(self):
        connection = self.connection(
            b"stream: OK\x00"
        )

        with patch(
            "security.backends.clamav.socket.create_connection",
            return_value=connection,
        ) as factory:

            result = ClamAVBackend().scan(
                BytesIO(b"test")
            )

        self.assertEqual(result.status, ScanStatus.CLEAN)

        self.assertEqual(
            factory.call_args.args[0],
            ("127.0.0.1", 3310),
        )


if __name__ == "__main__":
    unittest.main()
