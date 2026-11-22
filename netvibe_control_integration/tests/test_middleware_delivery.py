"""Offline tests for HTTP metric queue integration."""

import asyncio
import os
import unittest
from unittest.mock import Mock, patch

from django.conf import settings

if not settings.configured:
    settings.configure(
        DEFAULT_CHARSET="utf-8",
    )

from django.http import HttpRequest, HttpResponse

from netvibe_control_integration import middleware
from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)


class HTTPMetricsDeliveryTests(unittest.TestCase):

    def setUp(self):
        self.request = HttpRequest()

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(
                middleware._http_delivery_enabled()
            )

    def test_requires_both_opt_ins(self):
        cases = (
            ({}, False),
            ({"NETVIBE_CONTROL_ENABLED": "true"}, False),
            ({
                "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "true"
            }, False),
            ({
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "true",
            }, True),
        )

        for env, expected in cases:
            with self.subTest(env=env):
                self.assertEqual(
                    middleware._http_delivery_enabled(env),
                    expected,
                )

    def test_sync_request_collects_without_delivery(self):
        handler = middleware.HTTPResponseTimingMiddleware(
            lambda request: HttpResponse("ok")
        )

        with patch.dict(os.environ, {}, clear=True):
            with patch.object(
                middleware,
                "_submit_http_measurement",
            ) as submit:
                response = handler(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(
            self.request.netvibe_http_timing,
            PerformanceMeasurement,
        )
        submit.assert_called_once()

    def test_async_request_collects_measurement(self):
        async def handler(request):
            return HttpResponse("ok")

        wrapped = middleware.HTTPResponseTimingMiddleware(
            handler
        )

        with patch.object(
            middleware,
            "_submit_http_measurement",
        ) as submit:
            response = asyncio.run(
                wrapped(self.request)
            )

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(
            self.request.netvibe_http_timing,
            PerformanceMeasurement,
        )
        submit.assert_called_once()

    def test_queue_failure_does_not_break_response(self):
        handler = middleware.HTTPResponseTimingMiddleware(
            lambda request: HttpResponse("ok")
        )

        with patch.object(
            middleware,
            "_submit_http_measurement",
            side_effect=RuntimeError("simulated failure"),
        ):
            response = handler(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(
            self.request.netvibe_http_timing,
            PerformanceMeasurement,
        )

    def test_disabled_mode_never_constructs_queue(self):
        metric = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=12.0,
        )

        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "netvibe_control_integration.delivery."
                "MetricDeliveryQueue"
            ) as queue_class:
                middleware._submit_http_measurement(metric)
                queue_class.assert_not_called()

    def test_enabled_mode_submits_to_mocked_queue(self):
        metric = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=12.0,
        )

        fake_queue = Mock()

        with patch.dict(
            os.environ,
            {
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "true",
            },
            clear=True,
        ):
            with patch.object(
                middleware,
                "_delivery_queue",
                fake_queue,
            ):
                middleware._submit_http_measurement(metric)

        fake_queue.submit.assert_called_once_with(metric)

    def test_queue_submission_exception_is_isolated(self):
        metric = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=12.0,
        )

        fake_queue = Mock()
        fake_queue.submit.side_effect = RuntimeError(
            "simulated queue failure"
        )

        with patch.dict(
            os.environ,
            {
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "true",
            },
            clear=True,
        ):
            with patch.object(
                middleware,
                "_delivery_queue",
                fake_queue,
            ):
                middleware._submit_http_measurement(metric)

        fake_queue.submit.assert_called_once_with(metric)


if __name__ == "__main__":
    unittest.main()
