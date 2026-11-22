"""Offline tests for DeCode performance collectors."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
    elapsed_milliseconds,
    measure_database_latency,
)
from netvibe_control_integration.middleware import (
    HTTPResponseTimingMiddleware,
)


class TimingTests(unittest.TestCase):
    def test_elapsed_milliseconds(self):
        self.assertAlmostEqual(
            elapsed_milliseconds(1.0, 1.025),
            25.0,
        )

    def test_rejects_reversed_clock(self):
        with self.assertRaises(ValueError):
            elapsed_milliseconds(2.0, 1.0)

    def test_rejects_invalid_clock(self):
        for value in (True, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    elapsed_milliseconds(value, 2.0)

    def test_measurement_builds_valid_payload(self):
        measurement = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=42.5,
        )
        payload = measurement.as_payload()
        self.assertEqual(payload["value"], 42.5)
        self.assertEqual(payload["unit"], "ms")


class DatabaseCollectorTests(unittest.TestCase):
    @patch(
        "netvibe_control_integration.collectors.connections"
    )
    def test_read_only_query(self, connections):
        cursor = Mock()
        cursor.fetchone.return_value = (1,)

        context = Mock()
        context.__enter__ = Mock(return_value=cursor)
        context.__exit__ = Mock(return_value=False)

        connections.__getitem__.return_value.cursor.return_value = context

        clock = Mock(side_effect=[1.0, 1.012])

        measurement = measure_database_latency(clock=clock)

        self.assertEqual(
            measurement.name,
            "decode.database.latency_ms",
        )
        self.assertAlmostEqual(measurement.value, 12.0)

        cursor.execute.assert_called_once_with("SELECT 1")

    @patch(
        "netvibe_control_integration.collectors.connections"
    )
    def test_bad_database_result(self, connections):
        cursor = Mock()
        cursor.fetchone.return_value = (0,)

        context = Mock()
        context.__enter__ = Mock(return_value=cursor)
        context.__exit__ = Mock(return_value=False)

        connections.__getitem__.return_value.cursor.return_value = context

        with self.assertRaises(RuntimeError):
            measure_database_latency(
                clock=Mock(side_effect=[1.0, 1.01])
            )


class HTTPMiddlewareTests(unittest.TestCase):
    @patch(
        "netvibe_control_integration.middleware.time.perf_counter"
    )
    def test_http_response_duration(self, clock):
        clock.side_effect = [1.0, 1.05]

        request = SimpleNamespace()
        response = SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(
            lambda request: response
        )

        actual = middleware(request)

        self.assertIs(actual, response)
        self.assertAlmostEqual(
            request.netvibe_http_timing.value,
            50.0,
        )

    @patch(
        "netvibe_control_integration.middleware.time.perf_counter"
    )
    def test_timing_on_view_exception(self, clock):
        clock.side_effect = [1.0, 1.02]

        request = SimpleNamespace()

        def failing_view(request):
            raise RuntimeError("View failed.")

        middleware = HTTPResponseTimingMiddleware(
            failing_view
        )

        with self.assertRaises(RuntimeError):
            middleware(request)

        self.assertAlmostEqual(
            request.netvibe_http_timing.value,
            20.0,
        )
