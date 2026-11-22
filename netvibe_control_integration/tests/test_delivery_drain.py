"""Deterministic offline tests for graceful metric queue shutdown."""

import math
import threading
import unittest

from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)
from netvibe_control_integration.delivery import (
    MetricDeliveryQueue,
)


class DeliveryDrainTests(unittest.TestCase):
    def setUp(self):
        self.metric = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=15.0,
        )
        self.enabled = {
            "NETVIBE_CONTROL_ENABLED": "true",
        }

    def test_graceful_drain_processes_pending(self):
        entered = threading.Event()
        release = threading.Event()
        received = []

        def reporter(metric, *, environ=None):
            received.append(metric.value)
            if len(received) == 1:
                entered.set()
                release.wait(2)

        delivery = MetricDeliveryQueue(reporter=reporter)

        try:
            self.assertTrue(
                delivery.submit(
                    self.metric,
                    environ=self.enabled,
                ).accepted
            )

            self.assertTrue(entered.wait(2))

            second = PerformanceMeasurement(
                name="decode.http.response_ms",
                value=20.0,
            )

            self.assertTrue(
                delivery.submit(
                    second,
                    environ=self.enabled,
                ).accepted
            )

            self.assertFalse(
                delivery.shutdown(
                    drain=True,
                    timeout=0,
                )
            )

            self.assertEqual(
                delivery.submit(
                    self.metric,
                    environ=self.enabled,
                ).reason,
                "closed",
            )

        finally:
            release.set()
            self.assertTrue(
                delivery.shutdown(
                    drain=True,
                    timeout=2,
                )
            )

        self.assertEqual(received, [15.0, 20.0])
        self.assertEqual(delivery.pending_count(), 0)

    def test_immediate_shutdown_discards_pending(self):
        entered = threading.Event()
        release = threading.Event()
        received = []

        def reporter(metric, *, environ=None):
            received.append(metric.value)
            entered.set()
            release.wait(2)

        delivery = MetricDeliveryQueue(reporter=reporter)

        try:
            self.assertTrue(
                delivery.submit(
                    self.metric,
                    environ=self.enabled,
                ).accepted
            )
            self.assertTrue(entered.wait(2))

            second = PerformanceMeasurement(
                name="decode.http.response_ms",
                value=30.0,
            )

            self.assertTrue(
                delivery.submit(
                    second,
                    environ=self.enabled,
                ).accepted
            )

            self.assertFalse(
                delivery.shutdown(
                    drain=False,
                    timeout=0,
                )
            )
            self.assertEqual(delivery.pending_count(), 0)

        finally:
            release.set()
            self.assertTrue(
                delivery.shutdown(timeout=2)
            )

        self.assertEqual(received, [15.0])

    def test_graceful_shutdown_without_worker(self):
        delivery = MetricDeliveryQueue()
        self.assertTrue(
            delivery.shutdown(drain=True)
        )

    def test_shutdown_idempotent(self):
        delivery = MetricDeliveryQueue()
        self.assertTrue(delivery.shutdown())
        self.assertTrue(delivery.shutdown())

    def test_shutdown_mode_cannot_change_after_close(self):
        delivery = MetricDeliveryQueue()
        self.assertTrue(delivery.shutdown(drain=False))
        self.assertTrue(
            delivery.shutdown(drain=True)
        )

    def test_nonfinite_timeout_rejected(self):
        delivery = MetricDeliveryQueue()

        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    delivery.shutdown(timeout=value)

    def test_invalid_drain_option_rejected(self):
        delivery = MetricDeliveryQueue()

        for value in (None, 1, "true"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    delivery.shutdown(drain=value)

    def test_disabled_does_not_start_worker(self):
        delivery = MetricDeliveryQueue()

        result = delivery.submit(
            self.metric,
            environ={},
        )

        self.assertEqual(result.reason, "disabled")
        self.assertIsNone(delivery._worker)
