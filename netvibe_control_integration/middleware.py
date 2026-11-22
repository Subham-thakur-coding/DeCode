"""Failure-safe synchronous/asynchronous HTTP timing middleware.

Local measurements are always collected. Background delivery
requires both explicit environment flags to be enabled.
No worker starts on import.
"""

import os
import threading
import time

from asgiref.sync import (
    iscoroutinefunction,
    markcoroutinefunction,
)

from .collectors import (
    PerformanceMeasurement,
    elapsed_milliseconds,
)
from .config import is_control_enabled


_delivery_lock = threading.Lock()
_delivery_queue = None


def _http_delivery_enabled(environ=None):
    env = os.environ if environ is None else environ

    try:
        return (
            is_control_enabled(env)
            and env.get(
                "NETVIBE_CONTROL_HTTP_METRICS_ENABLED",
                "",
            ).strip().lower() == "true"
        )
    except Exception:
        return False


def _submit_http_measurement(measurement):
    global _delivery_queue

    if not _http_delivery_enabled():
        return

    try:
        with _delivery_lock:
            if _delivery_queue is None:
                from .delivery import MetricDeliveryQueue

                _delivery_queue = MetricDeliveryQueue(
                    maxsize=100,
                )

            delivery = _delivery_queue

        delivery.submit(measurement)
    except Exception:
        return


class HTTPResponseTimingMiddleware:
    """Measure handler duration without affecting request behavior."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self._is_async = iscoroutinefunction(get_response)

        if self._is_async:
            markcoroutinefunction(self)

    @staticmethod
    def _safe_start():
        try:
            return time.perf_counter()
        except Exception:
            return None

    @staticmethod
    def _safe_record(request, start):
        if start is None:
            return

        try:
            end = time.perf_counter()

            measurement = PerformanceMeasurement(
                name="decode.http.response_ms",
                value=elapsed_milliseconds(start, end),
            )

            request.netvibe_http_timing = measurement

        except Exception:
            return

        try:
            _submit_http_measurement(measurement)
        except Exception:
            return

    def __call__(self, request):
        if self._is_async:
            return self._async_call(request)

        start = self._safe_start()

        try:
            return self.get_response(request)
        finally:
            self._safe_record(request, start)

    async def _async_call(self, request):
        start = self._safe_start()

        try:
            return await self.get_response(request)
        finally:
            self._safe_record(request, start)
