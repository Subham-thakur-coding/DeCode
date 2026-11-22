"""Superadmin-only, manually triggered production health reporting."""

import logging

from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from moderation.permissions import is_superuser

from .checks import evaluate_application_health
from .config import is_control_enabled
from .health import report_health


logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 60
COOLDOWN_KEY = "netvibe-control:manual-health-report:v1"


@csrf_protect
@require_POST
def trigger_health_report(request):
    """Evaluate this running instance and report to NetVibe Control."""

    if not is_superuser(request.user):
        return JsonResponse(
            {"ok": False, "error": "Forbidden."},
            status=403,
        )

    if not is_control_enabled():
        return JsonResponse(
            {"ok": False, "error": "Integration disabled."},
            status=503,
        )

    # Shared atomic add provides a cooldown across Render workers.
    # Cache errors fail closed rather than bypassing the limit.
    try:
        acquired = cache.add(
            COOLDOWN_KEY,
            "processing",
            timeout=COOLDOWN_SECONDS,
        )
    except Exception:
        logger.warning("Health reporting rate limiter unavailable.")
        return JsonResponse(
            {"ok": False, "error": "Reporting unavailable."},
            status=503,
        )

    if not acquired:
        return JsonResponse(
            {"ok": False, "error": "Reporting cooldown active."},
            status=429,
        )

    try:
        health = evaluate_application_health()
        result = report_health(
            status=health.status,
            message=health.message,
        )
    except Exception:
        logger.warning("Health reporting operation failed.")
        return JsonResponse(
            {"ok": False, "error": "Reporting failed."},
            status=502,
        )

    if not result.success:
        return JsonResponse(
            {
                "ok": False,
                "error": "Health report was not accepted.",
            },
            status=502,
        )

    return JsonResponse(
        {
            "ok": True,
            "status": health.status,
            "accepted": True,
        },
        status=200,
    )
