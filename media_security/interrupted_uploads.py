from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from .models import MediaReservation


DEFAULT_INSPECTION_LIMIT = 25
MAX_INSPECTION_LIMIT = 100
MIN_INTERRUPTED_AGE_HOURS = 24


def inspect_interrupted_uploads(
    *,
    limit=DEFAULT_INSPECTION_LIMIT,
):

    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_INSPECTION_LIMIT
    ):
        raise ValueError(
            "Inspection limit must be between 1 and 100."
        )

    cutoff = timezone.now() - timedelta(
        hours=MIN_INTERRUPTED_AGE_HOURS
    )

    candidates = MediaReservation.objects.filter(
        state=MediaReservation.State.RESERVED,
        updated_at__lte=cutoff,
    )

    totals = candidates.aggregate(
        retained_bytes=Sum("size"),
    )

    selected = list(
        candidates.order_by("updated_at", "pk")
        .values("id", "scope", "size", "updated_at")[:limit]
    )

    total = candidates.count()

    return {
        "stale_reserved": total,
        "retained_bytes": totals["retained_bytes"] or 0,
        "selected": len(selected),
        "has_more": total > len(selected),
        "reservations": selected,
        "automatic_release": False,
    }
