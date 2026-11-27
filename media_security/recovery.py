import logging

from datetime import timedelta

from django.utils import timezone

from .lifecycle import cleanup_media
from .models import MediaReservation


logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 25
MAX_BATCH_SIZE = 100
MIN_CLEANUP_AGE_MINUTES = 15


def inspect_media_recovery():
    from django.db.models import Count, Q

    now = timezone.now()

    cutoff = now - timedelta(
        minutes=MIN_CLEANUP_AGE_MINUTES
    )

    return MediaReservation.objects.aggregate(
        reserved=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.RESERVED,
            ),
        ),
        stored=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.STORED,
            ),
        ),
        cleanup=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.CLEANUP,
            ),
        ),
        released=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.RELEASED,
            ),
        ),
        stale_reserved=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.RESERVED,
                updated_at__lte=cutoff,
            ),
        ),
        eligible_cleanup=Count(
            "pk",
            filter=Q(
                state=MediaReservation.State.CLEANUP,
                updated_at__lte=cutoff,
            ),
        ),
    )


def recover_pending_cleanup(
    *,
    limit=DEFAULT_BATCH_SIZE,
    execute=False,
):

    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_BATCH_SIZE
    ):
        raise ValueError(
            "Cleanup batch size must be between 1 and 100."
        )

    cutoff = timezone.now() - timedelta(
        minutes=MIN_CLEANUP_AGE_MINUTES
    )

    candidates = list(
        MediaReservation.objects.filter(
            state=MediaReservation.State.CLEANUP,
            updated_at__lte=cutoff,
        )
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )

    result = {
        "selected": len(candidates),
        "released": 0,
        "retained": 0,
        "skipped": 0,
        "executed": bool(execute),
    }

    if not execute:
        return result

    for reservation_id in candidates:

        eligible = MediaReservation.objects.filter(
            pk=reservation_id,
            state=MediaReservation.State.CLEANUP,
            updated_at__lte=cutoff,
        ).exists()

        if not eligible:
            result["skipped"] += 1
            continue

        try:
            released = cleanup_media(
                reservation_id
            )

        except Exception as exc:
            logger.warning(
                "Media cleanup retry failed: %s",
                type(exc).__name__,
            )

            result["retained"] += 1
            continue

        if released:
            result["released"] += 1
        else:
            result["retained"] += 1

    return result
