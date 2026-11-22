"""Explicit, failure-safe adapter for local performance measurements."""

from dataclasses import dataclass

from .collectors import PerformanceMeasurement
from .config import is_control_enabled
from .metrics import report_metric


@dataclass(frozen=True)
class MeasurementReportResult:
    attempted: bool
    success: bool
    error: str | None = None


def report_measurement(
    measurement,
    *,
    environ=None,
    client=None,
):
    """Report one measurement only when explicitly enabled.

    No reporting is performed when Control integration is disabled.
    Exceptions are sanitized and never exposed to callers.
    """

    if not is_control_enabled(environ):
        return MeasurementReportResult(
            attempted=False,
            success=False,
        )

    if not isinstance(measurement, PerformanceMeasurement):
        return MeasurementReportResult(
            attempted=False,
            success=False,
            error="Invalid performance measurement.",
        )

    try:
        # Validate against the existing D24 payload contract.
        measurement.as_payload()

        result = report_metric(
            name=measurement.name,
            value=measurement.value,
            unit=measurement.unit,
            environ=environ,
            client=client,
        )

        return MeasurementReportResult(
            attempted=bool(result.sent),
            success=bool(result.success),
            error=result.error,
        )

    except Exception:
        return MeasurementReportResult(
            attempted=False,
            success=False,
            error="Performance metric reporting failed.",
        )
