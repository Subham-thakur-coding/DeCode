"""Permanent regression tests for safe HTTP timing."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from asgiref.sync import iscoroutinefunction

from netvibe_control_integration.middleware import (
    HTTPResponseTimingMiddleware,
)


class MiddlewareHardeningTests(unittest.TestCase):
    def test_sync_success(self):
        request = SimpleNamespace()
        response = SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(
            lambda req: response
        )

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[1.0, 1.025],
        ):
            result = middleware(request)

        self.assertIs(result, response)
        self.assertAlmostEqual(
            request.netvibe_http_timing.value,
            25.0,
        )

    def test_start_clock_failure_does_not_break_response(self):
        request = SimpleNamespace()
        response = SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(
            lambda req: response
        )

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=RuntimeError("Clock unavailable"),
        ):
            result = middleware(request)

        self.assertIs(result, response)
        self.assertFalse(
            hasattr(request, "netvibe_http_timing")
        )

    def test_end_clock_failure_does_not_break_response(self):
        request = SimpleNamespace()
        response = SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(
            lambda req: response
        )

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[1.0, RuntimeError("Clock unavailable")],
        ):
            result = middleware(request)

        self.assertIs(result, response)

    def test_original_exception_is_preserved(self):
        request = SimpleNamespace()

        def failing_view(req):
            raise ValueError("Original application failure")

        middleware = HTTPResponseTimingMiddleware(
            failing_view
        )

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[1.0, RuntimeError("Clock unavailable")],
        ):
            with self.assertRaisesRegex(
                ValueError,
                "Original application failure",
            ):
                middleware(request)

    def test_async_handler_is_recognized(self):
        async def handler(request):
            await asyncio.sleep(0)
            return SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(handler)

        self.assertTrue(iscoroutinefunction(middleware))

    def test_async_success_and_measurement(self):
        async def handler(request):
            await asyncio.sleep(0)
            return SimpleNamespace(status_code=200)

        request = SimpleNamespace()
        middleware = HTTPResponseTimingMiddleware(handler)

        async def execute():
            return await middleware(request)

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[2.0, 2.020],
        ):
            response = asyncio.run(execute())

        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(
            request.netvibe_http_timing.value,
            20.0,
        )

    def test_async_clock_failure_does_not_break_response(self):
        async def handler(request):
            return SimpleNamespace(status_code=200)

        request = SimpleNamespace()
        middleware = HTTPResponseTimingMiddleware(handler)

        async def execute():
            return await middleware(request)

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=RuntimeError("Clock unavailable"),
        ):
            response = asyncio.run(execute())

        self.assertEqual(response.status_code, 200)

    def test_async_original_exception_is_preserved(self):
        async def handler(request):
            raise ValueError("Original async failure")

        request = SimpleNamespace()
        middleware = HTTPResponseTimingMiddleware(handler)

        async def execute():
            return await middleware(request)

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[1.0, RuntimeError("Clock unavailable")],
        ):
            with self.assertRaisesRegex(
                ValueError,
                "Original async failure",
            ):
                asyncio.run(execute())

    def test_recording_attribute_failure_is_safe(self):
        class RestrictedRequest:
            __slots__ = ()

        request = RestrictedRequest()
        response = SimpleNamespace(status_code=200)

        middleware = HTTPResponseTimingMiddleware(
            lambda req: response
        )

        with patch(
            "netvibe_control_integration.middleware.time.perf_counter",
            side_effect=[1.0, 1.01],
        ):
            result = middleware(request)

        self.assertIs(result, response)
