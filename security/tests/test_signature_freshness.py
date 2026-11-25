"""Runtime antivirus signature freshness regression tests."""

import unittest

from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import MagicMock, patch

from security.backends.clamav import ClamAVBackend
from security.exceptions import (
    ScannerConfigurationError,
    ScannerUnavailableError,
)
from security.results import ScanStatus


class SignatureFreshnessTests(unittest.TestCase):

    NOW = datetime(
        2026, 11, 24, 12, 0, 0,
        tzinfo=timezone.utc,
    )

    def version(self, timestamp, database=28193):
        weekday = ClamAVBackend.WEEKDAYS[
            timestamp.weekday()
        ]

        month = tuple(ClamAVBackend.MONTHS)[
            timestamp.month - 1
        ]

        return (
            f"ClamAV 1.5.4/{database}/"
            f"{weekday} {month} {timestamp.day:02d} "
            f"{timestamp.hour:02d}:"
            f"{timestamp.minute:02d}:"
            f"{timestamp.second:02d} "
            f"{timestamp.year:04d}"
        )

    def check(self, version):
        return ClamAVBackend._signature_health(
            version,
            now=self.NOW,
        )

    def backend(self):
        return ClamAVBackend(
            enforce_signature_freshness=True,
        )

    def connection(self, response=b"stream: OK\x00"):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.recv.return_value = response
        return connection

    def test_fresh_database(self):
        health = self.check(
            self.version(self.NOW - timedelta(hours=12))
        )
        self.assertTrue(health.available)

    def test_stale_database(self):
        health = self.check(
            self.version(self.NOW - timedelta(hours=49))
        )
        self.assertFalse(health.available)
        self.assertEqual(
            health.reason_code,
            "SCANNER_SIGNATURE_STALE",
        )

    def test_exact_age_limit(self):
        health = self.check(
            self.version(self.NOW - timedelta(hours=48))
        )
        self.assertFalse(health.available)

    def test_just_inside_age_limit(self):
        health = self.check(
            self.version(
                self.NOW - timedelta(
                    hours=47,
                    minutes=59,
                    seconds=59,
                )
            )
        )
        self.assertTrue(health.available)

    def test_future_database(self):
        health = self.check(
            self.version(self.NOW + timedelta(minutes=6))
        )
        self.assertFalse(health.available)
        self.assertEqual(
            health.reason_code,
            "SCANNER_SIGNATURE_FUTURE",
        )

    def test_small_clock_skew(self):
        health = self.check(
            self.version(self.NOW + timedelta(minutes=2))
        )
        self.assertTrue(health.available)

    def test_invalid_version_responses(self):
        for version in (
            "",
            "COMMAND UNAVAILABLE",
            "ClamAV controlled-test",
            "ClamAV 1.5.4",
            "ClamAV 1.5.4/0/Tue Nov 24 12:00:00 2026",
            "ClamAV 1.5.4/28193/Tue Feb 30 12:00:00 2026",
            "ClamAV 1.5.4/28193/Mon Nov 24 12:00:00 2026",
            None,
        ):
            with self.subTest(version=version):
                self.assertFalse(
                    self.check(version).available
                )

    def test_invalid_policy_configuration(self):
        with self.assertRaises(ScannerConfigurationError):
            ClamAVBackend(
                enforce_signature_freshness="false"
            )

    def test_stale_database_blocks_before_scan(self):
        backend = self.backend()

        stale = self.version(
            datetime.now(timezone.utc)
            - timedelta(hours=49)
        )

        with patch.object(
            backend, "_command", return_value=stale
        ), patch.object(
            backend, "_connect"
        ) as connect:

            with self.assertRaises(ScannerUnavailableError):
                backend.scan(BytesIO(b"test"))

        connect.assert_not_called()

    def test_fresh_database_allows_complete_scan(self):
        backend = self.backend()
        fresh = self.version(datetime.now(timezone.utc))

        with patch.object(
            backend, "_command", return_value=fresh
        ) as command, patch.object(
            backend,
            "_connect",
            return_value=self.connection(),
        ):
            stream = BytesIO(b"test")
            verdict = backend.scan(stream)

        self.assertEqual(verdict.status, ScanStatus.CLEAN)
        self.assertEqual(stream.tell(), 4)
        self.assertEqual(command.call_count, 2)

    def test_stale_after_scan_blocks_clean_verdict(self):
        backend = self.backend()
        now = datetime.now(timezone.utc)

        with patch.object(
            backend,
            "_command",
            side_effect=[
                self.version(now),
                self.version(now - timedelta(hours=49)),
            ],
        ), patch.object(
            backend,
            "_connect",
            return_value=self.connection(),
        ):
            with self.assertRaises(ScannerUnavailableError):
                backend.scan(BytesIO(b"test"))

    def test_database_change_blocks_clean_verdict(self):
        backend = self.backend()
        now = datetime.now(timezone.utc)

        with patch.object(
            backend,
            "_command",
            side_effect=[
                self.version(now, 28193),
                self.version(now, 28194),
            ],
        ), patch.object(
            backend,
            "_connect",
            return_value=self.connection(),
        ):
            with self.assertRaises(ScannerUnavailableError):
                backend.scan(BytesIO(b"test"))

    def test_healthcheck_rejects_stale_database(self):
        backend = self.backend()

        stale = self.version(
            datetime.now(timezone.utc)
            - timedelta(hours=49)
        )

        with patch.object(
            backend,
            "_command",
            side_effect=["PONG", stale],
        ):
            health = backend.healthcheck()

        self.assertFalse(health.available)
        self.assertEqual(
            health.reason_code,
            "SCANNER_SIGNATURE_STALE",
        )

    def test_infected_verdict_remains_blocked(self):
        backend = self.backend()
        fresh = self.version(datetime.now(timezone.utc))

        with patch.object(
            backend, "_command", return_value=fresh
        ), patch.object(
            backend,
            "_connect",
            return_value=self.connection(
                b"stream: Controlled.Test FOUND\x00"
            ),
        ):
            verdict = backend.scan(BytesIO(b"test"))

        self.assertEqual(verdict.status, ScanStatus.INFECTED)

    def test_recovery_after_stale_database(self):
        backend = self.backend()
        now = datetime.now(timezone.utc)

        with patch.object(
            backend,
            "_command",
            side_effect=[
                self.version(now - timedelta(hours=49)),
                self.version(now),
                self.version(now),
            ],
        ), patch.object(
            backend,
            "_connect",
            return_value=self.connection(),
        ):
            with self.assertRaises(ScannerUnavailableError):
                backend.scan(BytesIO(b"test"))

            result = backend.scan(BytesIO(b"test"))

        self.assertTrue(result.is_clean)

    def test_existing_development_behavior_preserved(self):
        backend = ClamAVBackend()

        with patch.object(
            backend, "_command"
        ) as command, patch.object(
            backend,
            "_connect",
            return_value=self.connection(),
        ):
            result = backend.scan(BytesIO(b"test"))

        self.assertTrue(result.is_clean)
        command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
