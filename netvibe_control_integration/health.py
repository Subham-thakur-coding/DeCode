"""Opt-in health reporting from DeCode to NetVibe Control."""

import json

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from .config import (
    ControlIntegrationError,
    create_control_client,
    is_control_enabled,
)


MAX_HEALTH_REQUEST_BYTES = 2048

@dataclass(frozen=True)
class HealthReportResult:
    """Sanitized outcome of a health-reporting attempt."""

    sent: bool
    success: bool
    status_code: int | None = None
    error: str | None = None


def report_health(
    *,
    status: str,
    message: str = "",
    environ: Mapping[str, str] | None = None,
    client=None,
) -> HealthReportResult:
    """Send an explicit health observation through the Control SDK.

    This function does not schedule itself or run at Django startup.
    An injected client is intended for isolated tests.
    """
    env = os.environ if environ is None else environ

    if not is_control_enabled(env):
        return HealthReportResult(
            sent=False,
            success=False,
            error="Control integration disabled.",
        )

    application_id = env.get(
        "NETVIBE_CONTROL_APPLICATION_ID", ""
    )

    try:
        application_id = str(uuid.UUID(application_id))
    except (ValueError, TypeError, AttributeError):
        return HealthReportResult(
            sent=False,
            success=False,
            error="Invalid Control application ID.",
        )

    if (
        not isinstance(status, str)
        or status not in {"HEALTHY", "DEGRADED", "DOWN"}
    ):
        return HealthReportResult(
            sent=False,
            success=False,
            error="Invalid health status.",
        )

    if not isinstance(message, str) or len(message) > 500:
        return HealthReportResult(
            sent=False,
            success=False,
            error="Invalid health message.",
        )

    try:
        if client is None:
            client = create_control_client(env)
    except ControlIntegrationError:
        return HealthReportResult(
            sent=False,
            success=False,
            error="Control configuration is invalid.",
        )

    if client is None:
        return HealthReportResult(
            sent=False,
            success=False,
            error="Control client unavailable.",
        )

    observed_at = (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )

    payload = {
        "status": status,
        "message": message,
        "observed_at": observed_at,
    }

    try:
        encoded_payload = json.dumps(
            payload,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError, OverflowError):
        return HealthReportResult(
            sent=False,
            success=False,
            error="Health payload serialization failed.",
        )

    if len(encoded_payload) > MAX_HEALTH_REQUEST_BYTES:
        return HealthReportResult(
            sent=False,
            success=False,
            error="Health payload exceeds the request size limit.",
        )

    path = f"/api/v1/monitoring/health/{application_id}/"

    try:
        result = client.safe_post(path, payload)
    except Exception:
        return HealthReportResult(
            sent=True,
            success=False,
            error="Control health request failed.",
        )

    if result.ok:
        return HealthReportResult(
            sent=True,
            success=True,
            status_code=result.status_code,
        )

    return HealthReportResult(
        sent=True,
        success=False,
        status_code=result.status_code,
        error="Control rejected the health report.",
    )
