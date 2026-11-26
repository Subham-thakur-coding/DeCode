from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)

from .models import MessageAttachment


ORPHAN_GRACE_HOURS = 24
DEFAULT_BATCH_SIZE = 25
MAX_BATCH_SIZE = 100


def orphan_candidates(cutoff):

    return (
        MediaReservation.objects.filter(
            scope=CHAT,
            state=MediaReservation.State.STORED,
            updated_at__lte=cutoff,
            chat_attachment__isnull=True,
        )
        .order_by("updated_at", "pk")
    )


@transaction.atomic
def schedule_stale_chat_orphan(
    reservation_id,
    cutoff,
):

    acquire_quota_lock()

    reservation = (
        MediaReservation.objects
        .select_for_update()
        .filter(
            pk=reservation_id,
            scope=CHAT,
            state=MediaReservation.State.STORED,
            updated_at__lte=cutoff,
        )
        .first()
    )

    if reservation is None:
        return False

    if MessageAttachment.objects.filter(
        reservation_id=reservation.pk,
    ).exists():
        return False

    mark_cleanup_required(reservation.pk)

    return True


def recover_chat_orphans(
    *,
    limit=DEFAULT_BATCH_SIZE,
    execute=False,
):

    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_BATCH_SIZE
    ):
        raise ValueError(
            "Batch size must be between 1 and 100."
        )

    if type(execute) is not bool:
        raise ValueError(
            "Execution flag must be boolean."
        )

    cutoff = timezone.now() - timedelta(
        hours=ORPHAN_GRACE_HOURS
    )

    candidates = list(
        orphan_candidates(cutoff)
        .values_list("pk", flat=True)[:limit]
    )

    result = {
        "selected": len(candidates),
        "scheduled": 0,
        "skipped": 0,
        "executed": execute,
    }

    if not execute:
        return result

    for reservation_id in candidates:

        if schedule_stale_chat_orphan(
            reservation_id,
            cutoff,
        ):
            result["scheduled"] += 1

        else:
            result["skipped"] += 1

    return result
