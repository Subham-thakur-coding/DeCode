"""Opt-in numerical metric reporting for NetVibe Control."""

import math
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from .config import (
    ControlIntegrationError,
    create_control_client,
    is_control_enabled,
)


METRIC_NAME_PATTERN = re.compile(
    r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$"
)

# Route is provisional until Control URL configuration is verified.
METRICS_ROUTE_TEMPLATE = (
    "/api/v1/monitoring/metrics/{application_id}/"
)


@dataclass(frozen=True)
class MetricReportResult:
    sent: bool
    success: bool
    status_code: int | None = None
    error: str | None = None


def build_metric_payload(
    *,
    name: str,
    value: int | float,
    unit: str = "",
    observed_at: datetime | None = None,
) -> dict:
    """Validate a measurement against the Control ingestion contract."""

    if (
        not isinstance(name, str)
        or len(name) > 80
        or METRIC_NAME_PATTERN.fullmatch(name) is None
    ):
        raise ValueError("Invalid metric name.")

    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        raise ValueError("Metric value must be numerical.")

    try:
        numeric_value = float(value)
    except (OverflowError, ValueError):
        raise ValueError("Invalid metric value.") from None

    if (
        not math.isfinite(numeric_value)
        or not -1.0e100 <= numeric_value <= 1.0e100
    ):
        raise ValueError("Metric value outside allowed range.")

    if not isinstance(unit, str) or len(unit) > 32:
        raise ValueError("Invalid metric unit.")

    if observed_at is None:
        observed_at = datetime.now(timezone.utc)

    if (
        not isinstance(observed_at, datetime)
        or observed_at.tzinfo is None
        or observed_at.utcoffset() is None
    ):
        raise ValueError("Timezone-aware timestamp required.")

    timestamp = observed_at.isoformat()

    if len(timestamp) > 64:
        raise ValueError("Invalid metric timestamp.")

    from datetime import timedelta

    if observed_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("Metric timestamp too far in future.")

    payload = {
        "name": name,
        "value": numeric_value,
        "unit": unit,
        "observed_at": timestamp,
    }

    import json

    encoded = json.dumps(
        payload,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")

    if len(encoded) > 2048:
        raise ValueError("Metric request too large.")

    return payload


def report_metric(
    *,
    name: str,
    value: int | float,
    unit: str = "",
    observed_at: datetime | None = None,
    environ: Mapping[str, str] | None = None,
    client=None,
) -> MetricReportResult:
    """Report one metric only when Control integration is enabled."""

    env = os.environ if environ is None else environ

    if not is_control_enabled(env):
        return MetricReportResult(
            sent=False,
            success=False,
            error="Control integration disabled.",
        )

    try:
        payload = build_metric_payload(
            name=name,
            value=value,
            unit=unit,
            observed_at=observed_at,
        )

        application_id = str(
            uuid.UUID(env.get("NETVIBE_CONTROL_APPLICATION_ID", ""))
        )

        active_client = (
            client if client is not None
            else create_control_client(env)
        )

        if active_client is None:
            return MetricReportResult(
                sent=False,
                success=False,
                error="Control client unavailable.",
            )

        path = METRICS_ROUTE_TEMPLATE.format(
            application_id=application_id
        )

        try:
            response = active_client.safe_post(path, payload)
        except Exception:
            return MetricReportResult(
                sent=True,
                success=False,
                error="Control metric transport failed.",
            )

        if response.ok and response.status_code == 201:
            return MetricReportResult(
                sent=True,
                success=True,
                status_code=201,
            )

        return MetricReportResult(
            sent=True,
            success=False,
            status_code=response.status_code,
            error="Control metric request unsuccessful.",
        )

    except (
        ValueError,
        TypeError,
        ControlIntegrationError,
        OverflowError,
        AttributeError,
    ):
        return MetricReportResult(
            sent=False,
            success=False,
            error="Metric configuration or payload invalid.",
        )
