"""Offline regression tests for bounded metric delivery."""

import queue
import threading
import unittest
from unittest.mock import Mock, patch

from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)
from netvibe_control_integration.delivery import (
    MetricDeliveryQueue,
)


class MetricDeliveryQueueTests(unittest.TestCase):
    def setUp(self):
        self.measurement = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=25.0,
        )
        self.enabled = {
            "NETVIBE_CONTROL_ENABLED": "true",
        }

    def test_invalid_capacity(self):
        for value in (0, -1, True, 10001):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    MetricDeliveryQueue(maxsize=value)

    def test_no_worker_on_creation(self):
        delivery = MetricDeliveryQueue(
            reporter=Mock()
        )
        self.assertIsNone(delivery._worker)

    def test_disabled_does_not_start_worker(self):
        reporter = Mock()
        delivery = MetricDeliveryQueue(
            reporter=reporter
        )

        result = delivery.submit(
            self.measurement,
            environ={},
        )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "disabled")
        self.assertIsNone(delivery._worker)
        reporter.assert_not_called()

    def test_invalid_measurement_rejected(self):
        delivery = MetricDeliveryQueue(
            reporter=Mock()
        )

        result = delivery.submit(
            object(),
            environ=self.enabled,
        )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "invalid")

    def test_invalid_payload_rejected(self):
        delivery = MetricDeliveryQueue(
            reporter=Mock()
        )

        bad = PerformanceMeasurement(
            name="INVALID METRIC",
            value=1,
        )

        result = delivery.submit(
            bad,
            environ=self.enabled,
        )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "invalid")

    def test_enabled_submission_delivered(self):
        event = threading.Event()

        def reporter(measurement, *, environ=None):
            event.set()

        delivery = MetricDeliveryQueue(
            reporter=reporter
        )

        result = delivery.submit(
            self.measurement,
            environ=self.enabled,
        )

        self.assertTrue(result.accepted)
        self.assertTrue(event.wait(timeout=2))

    def test_reporter_exception_is_isolated(self):
        event = threading.Event()

        def reporter(measurement, *, environ=None):
            event.set()
            raise RuntimeError("Simulated failure")

        delivery = MetricDeliveryQueue(
            reporter=reporter
        )

        result = delivery.submit(
            self.measurement,
            environ=self.enabled,
        )

        self.assertTrue(result.accepted)
        self.assertTrue(event.wait(timeout=2))

    def test_queue_full_drops_measurement(self):
        delivery = MetricDeliveryQueue(
            maxsize=1,
            reporter=Mock(),
        )

        # Keep the worker from consuming while testing capacity.
        with patch.object(
            delivery,
            "_run",
            return_value=None,
        ):
            delivery._queue.put_nowait(
                (self.measurement, self.enabled)
            )

            result = delivery.submit(
                self.measurement,
                environ=self.enabled,
            )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "full")

    def test_pending_count(self):
        delivery = MetricDeliveryQueue(
            reporter=Mock()
        )

        self.assertEqual(delivery.pending_count(), 0)
