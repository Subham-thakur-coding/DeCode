"""Remote scanner deadline and capacity tests."""

import threading
import time

from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase

from security.backends.base import ScannerLimits
from security.backends.remote import RemoteScannerBackend
from security.exceptions import (
    ScannerTimeoutError,
    ScannerUnavailableError,
)
from security.results import ScanStatus
from security.services import UploadScanningService


class RemoteDeadlineTests(SimpleTestCase):

    def setUp(self):
        self.slots = threading.BoundedSemaphore(2)

        self.slot_patch = patch.object(
            RemoteScannerBackend,
            "_request_slots",
            self.slots,
        )

        self.slot_patch.start()
        self.addCleanup(self.slot_patch.stop)

        self.backend = self.make_backend()

    def make_backend(self):
        return RemoteScannerBackend(
            endpoint="https://scanner.example.com",
            token="T" * 64,
            limits=ScannerLimits(
                connect_timeout=0.1,
                scan_timeout=0.2,
            ),
        )

    def request(self, backend=None, timeout=0.2):
        backend = backend or self.backend

        return backend._request(
            "GET",
            "/v1/health",
            deadline=time.monotonic() + timeout,
        )

    def wait_for_capacity(self):
        deadline = time.monotonic() + 3

        while time.monotonic() < deadline:
            acquired = 0

            try:
                for _ in range(2):
                    if self.slots.acquire(blocking=False):
                        acquired += 1

                if acquired == 2:
                    return

            finally:
                for _ in range(acquired):
                    self.slots.release()

            time.sleep(0.01)

        self.fail("Remote request capacity did not recover.")

    def test_default_capacity(self):
        self.assertEqual(
            RemoteScannerBackend.MAX_ACTIVE_REQUESTS,
            2,
        )

    def test_normal_request(self):
        with patch.object(
            self.backend,
            "_perform_request",
            return_value={"test": True},
        ):
            self.assertEqual(
                self.request(),
                {"test": True},
            )

        self.wait_for_capacity()

    def test_expired_deadline_does_not_start_worker(self):
        with patch.object(
            self.backend,
            "_perform_request",
        ) as perform:

            with self.assertRaises(ScannerTimeoutError):
                self.backend._request(
                    "GET",
                    "/v1/health",
                    deadline=time.monotonic() - 1,
                )

            perform.assert_not_called()

    def test_stalled_transport_releases_caller(self):
        release = threading.Event()
        entered = threading.Event()

        def stall(*args, **kwargs):
            entered.set()
            release.wait(5)
            return {"late": True}

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=stall,
        ):
            started = time.monotonic()

            try:
                with self.assertRaises(ScannerTimeoutError):
                    self.request()

                self.assertTrue(entered.is_set())

                self.assertLess(
                    time.monotonic() - started,
                    1.5,
                )

            finally:
                release.set()
                self.wait_for_capacity()

    def test_timed_out_worker_retains_slot(self):
        release = threading.Event()

        def stall(*args, **kwargs):
            release.wait(5)
            return {}

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=stall,
        ):
            try:
                with self.assertRaises(ScannerTimeoutError):
                    self.request()

                self.assertTrue(
                    self.slots.acquire(blocking=False)
                )

                try:
                    self.assertFalse(
                        self.slots.acquire(blocking=False)
                    )

                finally:
                    self.slots.release()

            finally:
                release.set()
                self.wait_for_capacity()

    def test_capacity_shared_across_instances(self):
        second = self.make_backend()
        third = self.make_backend()

        release = threading.Event()

        def stall(*args, **kwargs):
            release.wait(5)
            return {}

        with patch.object(
            RemoteScannerBackend,
            "_perform_request",
            side_effect=stall,
        ) as perform:

            try:
                with self.assertRaises(ScannerTimeoutError):
                    self.request(self.backend)

                with self.assertRaises(ScannerTimeoutError):
                    self.request(second)

                started = time.monotonic()

                with self.assertRaises(
                    ScannerUnavailableError
                ):
                    self.request(third)

                self.assertLess(
                    time.monotonic() - started,
                    0.15,
                )

                self.assertEqual(
                    perform.call_count,
                    2,
                )

            finally:
                release.set()
                self.wait_for_capacity()

    def test_worker_exception_releases_slot(self):
        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=ScannerUnavailableError(),
        ):
            with self.assertRaises(
                ScannerUnavailableError
            ):
                self.request()

        self.wait_for_capacity()

    def test_thread_start_failure_releases_slot(self):
        with patch(
            "security.backends.remote.threading.Thread.start",
            side_effect=RuntimeError("Controlled failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.request()

        self.wait_for_capacity()

    def test_late_result_is_rejected(self):
        release = threading.Event()

        def late(*args, **kwargs):
            release.wait(5)
            return {"status": "CLEAN"}

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=late,
        ):
            try:
                with self.assertRaises(ScannerTimeoutError):
                    self.request()

            finally:
                release.set()
                self.wait_for_capacity()

        with patch.object(
            self.backend,
            "_perform_request",
            return_value={"fresh": True},
        ):
            self.assertEqual(
                self.request(),
                {"fresh": True},
            )

    def test_scan_timeout_fails_closed(self):
        release = threading.Event()

        def stall(*args, **kwargs):
            release.wait(5)
            return {}

        service = UploadScanningService(self.backend)

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=stall,
        ):
            try:
                result = service.scan(
                    BytesIO(b"Controlled harmless upload.")
                )

                self.assertEqual(
                    result.status,
                    ScanStatus.ERROR,
                )

                self.assertEqual(
                    result.reason_code,
                    "SCANNER_TIMEOUT",
                )

                self.assertTrue(result.is_blocked)
                self.assertFalse(result.requires_incident)

            finally:
                release.set()
                self.wait_for_capacity()

    def test_healthcheck_timeout_is_unavailable(self):
        release = threading.Event()

        def stall(*args, **kwargs):
            release.wait(5)
            return {}

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=stall,
        ):
            try:
                health = self.backend.healthcheck()

                self.assertFalse(health.available)

                self.assertEqual(
                    health.reason_code,
                    "SCANNER_TIMEOUT",
                )

            finally:
                release.set()
                self.wait_for_capacity()

    def test_recovery_after_timeout(self):
        release = threading.Event()

        def stall(*args, **kwargs):
            release.wait(5)
            return {}

        with patch.object(
            self.backend,
            "_perform_request",
            side_effect=stall,
        ):
            try:
                with self.assertRaises(ScannerTimeoutError):
                    self.request()

            finally:
                release.set()
                self.wait_for_capacity()

        with patch.object(
            self.backend,
            "_perform_request",
            return_value={"recovered": True},
        ):
            self.assertEqual(
                self.request(),
                {"recovered": True},
            )
