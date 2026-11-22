"""Offline concurrency and Django request-stack integration tests."""

import asyncio
import os
import sys
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)

import django
django.setup()

from django.http import HttpResponse
from django.test import Client, override_settings
from django.urls import path

from netvibe_control_integration import middleware
from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)


ENABLED = {
    "NETVIBE_CONTROL_ENABLED": "true",
    "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "true",
}

DISABLED = {
    "NETVIBE_CONTROL_ENABLED": "false",
    "NETVIBE_CONTROL_HTTP_METRICS_ENABLED": "false",
}


def local_test_view(request):
    return HttpResponse("local middleware test")


class HTTPQueueIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.metric = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=10.0,
        )

    def test_disabled_never_creates_queue(self):
        with patch.dict(os.environ, DISABLED):
            with patch.object(
                middleware,
                "_delivery_queue",
                None,
            ):
                with patch(
                    "netvibe_control_integration.delivery."
                    "MetricDeliveryQueue"
                ) as factory:
                    middleware._submit_http_measurement(
                        self.metric
                    )
                    factory.assert_not_called()

    def test_concurrent_requests_create_one_queue(self):
        fake_queue = Mock()

        with patch.dict(os.environ, ENABLED):
            with patch.object(
                middleware,
                "_delivery_queue",
                None,
            ):
                with patch(
                    "netvibe_control_integration.delivery."
                    "MetricDeliveryQueue",
                    return_value=fake_queue,
                ) as factory:
                    with ThreadPoolExecutor(
                        max_workers=12
                    ) as executor:
                        list(executor.map(
                            middleware._submit_http_measurement,
                            [self.metric] * 48,
                        ))

                    factory.assert_called_once_with(
                        maxsize=100
                    )
                    self.assertEqual(
                        fake_queue.submit.call_count,
                        48,
                    )

    def test_closed_queue_preserves_response(self):
        fake_queue = Mock()
        fake_queue.submit.return_value = SimpleNamespace(
            accepted=False,
            reason="closed",
        )

        handler = middleware.HTTPResponseTimingMiddleware(
            lambda request: SimpleNamespace(
                status_code=200
            )
        )

        request = SimpleNamespace()

        with patch.dict(os.environ, ENABLED):
            with patch.object(
                middleware,
                "_delivery_queue",
                fake_queue,
            ):
                response = handler(request)

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(
            request.netvibe_http_timing,
            PerformanceMeasurement,
        )
        fake_queue.submit.assert_called_once()

    def test_sync_queue_exception_is_isolated(self):
        fake_queue = Mock()
        fake_queue.submit.side_effect = RuntimeError(
            "simulated queue failure"
        )

        handler = middleware.HTTPResponseTimingMiddleware(
            lambda request: SimpleNamespace(
                status_code=200
            )
        )

        with patch.dict(os.environ, ENABLED):
            with patch.object(
                middleware,
                "_delivery_queue",
                fake_queue,
            ):
                response = handler(SimpleNamespace())

        self.assertEqual(response.status_code, 200)

    def test_async_queue_exception_is_isolated(self):
        fake_queue = Mock()
        fake_queue.submit.side_effect = RuntimeError(
            "simulated queue failure"
        )

        async def response_handler(request):
            return SimpleNamespace(status_code=200)

        handler = middleware.HTTPResponseTimingMiddleware(
            response_handler
        )

        with patch.dict(os.environ, ENABLED):
            with patch.object(
                middleware,
                "_delivery_queue",
                fake_queue,
            ):
                response = asyncio.run(
                    handler(SimpleNamespace())
                )

        self.assertEqual(response.status_code, 200)

    def test_real_django_middleware_stack_offline(self):
        module_name = "_netvibe_offline_test_urls"
        url_module = types.ModuleType(module_name)
        url_module.urlpatterns = [
            path(
                "offline-middleware-test/",
                local_test_view,
            )
        ]

        original = sys.modules.get(module_name)
        sys.modules[module_name] = url_module

        try:
            with override_settings(
                ROOT_URLCONF=module_name,
                ALLOWED_HOSTS=["testserver"],
                MIDDLEWARE=[
                    "netvibe_control_integration.middleware."
                    "HTTPResponseTimingMiddleware",
                ],
            ):
                with patch.dict(os.environ, DISABLED):
                    with patch.object(
                        middleware,
                        "_delivery_queue",
                        None,
                    ):
                        with patch(
                            "netvibe_control_integration.delivery."
                            "MetricDeliveryQueue"
                        ) as factory:
                            response = Client().get(
                                "/offline-middleware-test/"
                            )

                            self.assertEqual(
                                response.status_code,
                                200,
                            )
                            self.assertEqual(
                                response.content,
                                b"local middleware test",
                            )
                            factory.assert_not_called()
        finally:
            if original is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = original


if __name__ == "__main__":
    unittest.main()
