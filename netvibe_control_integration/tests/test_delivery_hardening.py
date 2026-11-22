"""Offline lifecycle tests for D26 delivery hardening."""

import threading
import unittest
from unittest.mock import Mock, patch

from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)
from netvibe_control_integration.delivery import (
    MetricDeliveryQueue,
)


class DeliveryHardeningTests(unittest.TestCase):
    def setUp(self):
        self.measurement = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=12.5,
        )
        self.enabled = {
            "NETVIBE_CONTROL_ENABLED": "true",
        }

    def test_shutdown_before_start(self):
        delivery = MetricDeliveryQueue(reporter=Mock())
        self.assertTrue(delivery.shutdown())
        self.assertIsNone(delivery._worker)

    def test_submit_after_shutdown_rejected(self):
        delivery = MetricDeliveryQueue(reporter=Mock())
        delivery.shutdown()
        result = delivery.submit(
            self.measurement,
            environ=self.enabled,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "closed")

    def test_full_queue_does_not_start_worker(self):
        delivery = MetricDeliveryQueue(
            maxsize=1,
            reporter=Mock(),
        )
        delivery._queue.put_nowait(
            (self.measurement, self.enabled)
        )
        result = delivery.submit(
            self.measurement,
            environ=self.enabled,
        )
        self.assertEqual(result.reason, "full")
        self.assertIsNone(delivery._worker)
        delivery.shutdown()

    def test_successful_delivery_and_shutdown(self):
        received = threading.Event()

        def reporter(measurement, *, environ=None):
            received.set()

        delivery = MetricDeliveryQueue(reporter=reporter)
        result = delivery.submit(
            self.measurement,
            environ=self.enabled,
        )
        self.assertTrue(result.accepted)
        self.assertTrue(received.wait(2))
        self.assertTrue(delivery.shutdown(timeout=2))

    def test_blocked_reporter_shutdown_is_bounded(self):
        entered = threading.Event()
        release = threading.Event()

        def reporter(measurement, *, environ=None):
            entered.set()
            release.wait(2)

        delivery = MetricDeliveryQueue(reporter=reporter)
        try:
            result = delivery.submit(
                self.measurement,
                environ=self.enabled,
            )
            self.assertTrue(result.accepted)
            self.assertTrue(entered.wait(2))
            self.assertFalse(
                delivery.shutdown(timeout=0)
            )
        finally:
            release.set()
            delivery.shutdown(timeout=2)

    def test_shutdown_discards_pending(self):
        delivery = MetricDeliveryQueue(reporter=Mock())
        delivery._queue.put_nowait(
            (self.measurement, self.enabled)
        )
        self.assertTrue(delivery.shutdown())
        self.assertEqual(delivery.pending_count(), 0)

    def test_invalid_shutdown_timeout(self):
        delivery = MetricDeliveryQueue(reporter=Mock())
        for value in (-1, 31, True, "bad"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    delivery.shutdown(timeout=value)

    def test_worker_start_failure_is_isolated(self):
        delivery = MetricDeliveryQueue(reporter=Mock())

        with patch(
            "netvibe_control_integration.delivery.threading.Thread.start",
            side_effect=RuntimeError("start failure"),
        ):
            result = delivery.submit(
                self.measurement,
                environ=self.enabled,
            )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "unavailable")
        self.assertEqual(delivery.pending_count(), 0)

    def test_disabled_submission_creates_no_worker(self):
        delivery = MetricDeliveryQueue(reporter=Mock())
        result = delivery.submit(
            self.measurement,
            environ={},
        )
        self.assertEqual(result.reason, "disabled")
        self.assertIsNone(delivery._worker)
