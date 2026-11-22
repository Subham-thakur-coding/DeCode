"""Read-only local performance measurements."""

import math
import time
from dataclasses import dataclass

from django.db import connections

from .metrics import build_metric_payload


@dataclass(frozen=True)
class PerformanceMeasurement:
    name: str
    value: float
    unit: str = "ms"

    def as_payload(self):
        return build_metric_payload(
            name=self.name,
            value=self.value,
            unit=self.unit,
        )


def elapsed_milliseconds(start, end):
    """Convert monotonic clock measurements to milliseconds."""

    if not all(
        isinstance(item, (int, float))
        and not isinstance(item, bool)
        and math.isfinite(item)
        for item in (start, end)
    ):
        raise ValueError("Invalid timing values.")

    if end < start:
        raise ValueError("End time precedes start time.")

    return (end - start) * 1000.0


def measure_database_latency(
    database_alias="default",
    *,
    clock=None,
):
    """Execute one read-only SELECT 1 connectivity measurement."""

    if clock is None:
        clock = time.perf_counter

    start = clock()

    with connections[database_alias].cursor() as cursor:
        cursor.execute("SELECT 1")
        result = cursor.fetchone()

    end = clock()

    if result is None or result[0] != 1:
        raise RuntimeError("Database connectivity check failed.")

    return PerformanceMeasurement(
        name="decode.database.latency_ms",
        value=elapsed_milliseconds(start, end),
    )
