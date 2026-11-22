"""Bounded, best-effort metric delivery with graceful shutdown.

No worker starts on import. A worker starts only after an enabled,
valid measurement is accepted. Delivery is process-local and not durable.
"""

import math
import queue
import threading
from dataclasses import dataclass

from .collectors import PerformanceMeasurement
from .config import is_control_enabled
from .reporting import report_measurement


@dataclass(frozen=True)
class DeliverySubmission:
    accepted: bool
    reason: str


class MetricDeliveryQueue:
    """Single-worker bounded queue with explicit shutdown semantics."""

    def __init__(self, *, maxsize=100, reporter=None):
        if (
            not isinstance(maxsize, int)
            or isinstance(maxsize, bool)
            or not 1 <= maxsize <= 10000
        ):
            raise ValueError("Invalid queue capacity.")

        self._queue = queue.Queue(maxsize=maxsize)
        self._reporter = (
            reporter if reporter is not None
            else report_measurement
        )
        self._lock = threading.Lock()
        self._worker = None
        self._closed = False
        self._stop = threading.Event()
        self._drain = False

    def submit(self, measurement, *, environ=None):
        if not is_control_enabled(environ):
            return DeliverySubmission(False, "disabled")

        if not isinstance(measurement, PerformanceMeasurement):
            return DeliverySubmission(False, "invalid")

        try:
            measurement.as_payload()
        except Exception:
            return DeliverySubmission(False, "invalid")

        with self._lock:
            if self._closed:
                return DeliverySubmission(False, "closed")

            try:
                self._queue.put_nowait((measurement, environ))
            except queue.Full:
                return DeliverySubmission(False, "full")

            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(
                    target=self._run,
                    name="netvibe-metric-delivery",
                    daemon=True,
                )

                try:
                    self._worker.start()
                except Exception:
                    self._closed = True
                    self._stop.set()
                    self._discard_pending()
                    return DeliverySubmission(False, "unavailable")

        return DeliverySubmission(True, "queued")

    def _discard_pending(self):
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return
            else:
                self._queue.task_done()

    def _run(self):
        while True:
            if self._stop.is_set():
                if not self._drain:
                    return
                if self._queue.empty():
                    return

            try:
                measurement, environ = self._queue.get(
                    timeout=0.05
                )
            except queue.Empty:
                continue

            try:
                if not (
                    self._stop.is_set()
                    and not self._drain
                ):
                    self._reporter(
                        measurement,
                        environ=environ,
                    )
            except Exception:
                # Reporting errors never crash the worker.
                pass
            finally:
                self._queue.task_done()

    def shutdown(self, *, timeout=1.0, drain=False):
        """Close queue and request worker termination.

        drain=True processes accepted pending work before exit.
        drain=False discards pending work.

        Returns False if an in-flight reporter or pending drain
        prevents termination within timeout. The reporter itself
        cannot be forcibly interrupted.
        """
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or not 0 <= timeout <= 30
        ):
            raise ValueError("Invalid shutdown timeout.")

        if not isinstance(drain, bool):
            raise ValueError("Invalid drain option.")

        with self._lock:
            if not self._closed:
                self._closed = True
                self._drain = drain
                self._stop.set()

                if not drain:
                    self._discard_pending()

            worker = self._worker

        if worker is not None and worker.is_alive():
            if worker is threading.current_thread():
                return False

            worker.join(timeout=timeout)

        return worker is None or not worker.is_alive()

    def pending_count(self):
        return self._queue.qsize()
