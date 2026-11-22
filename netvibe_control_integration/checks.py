"""Read-only Django application health evaluation."""

from dataclasses import dataclass

from django.core.checks import ERROR, CRITICAL, run_checks
from django.db import connections


@dataclass(frozen=True)
class ApplicationHealth:
    status: str
    message: str


def evaluate_application_health(
    *,
    database_alias: str = "default",
) -> ApplicationHealth:
    """Evaluate critical Django checks and database connectivity.

    HEALTHY: no detected problems.
    DEGRADED: Django system-check errors.
    DOWN: database connectivity failure.

    This function performs no migrations or database writes.
    """
    try:
        issues = run_checks()
        critical_issues = [
            issue for issue in issues
            if issue.level >= ERROR
        ]
    except Exception:
        critical_issues = ["System check execution failed"]

    try:
        connection = connections[database_alias]

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()

        if row is None or row[0] != 1:
            raise RuntimeError("Unexpected database response")

    except Exception:
        return ApplicationHealth(
            status="DOWN",
            message="DeCode database connectivity check failed.",
        )

    if critical_issues:
        return ApplicationHealth(
            status="DEGRADED",
            message="DeCode Django system checks detected errors.",
        )

    return ApplicationHealth(
        status="HEALTHY",
        message="DeCode application and database operational.",
    )
