import uuid

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from media_security.lifecycle import require_autocommit
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)

from .models import PostPhoto


COMMUNITY_ORPHAN_AGE = timedelta(hours=24)

DEFAULT_RECOVERY_LIMIT = 25

MAX_RECOVERY_LIMIT = 100


def eligible_community_orphans():

    cutoff = (
        timezone.now()
        - COMMUNITY_ORPHAN_AGE
    )

    return MediaReservation.objects.filter(
        scope=COMMUNITY,
        state=MediaReservation.State.STORED,
        updated_at__lte=cutoff,
        community_photo__isnull=True,
    )


@transaction.atomic
def schedule_stale_community_orphan(
    reservation_id,
):

    if not isinstance(
        reservation_id,
        uuid.UUID,
    ):

        raise ValidationError(
            "Invalid reservation identifier."
        )

    acquire_quota_lock()

    reservation = (
        MediaReservation.objects
        .select_for_update()
        .filter(
            pk=reservation_id,
            scope=COMMUNITY,
            state=MediaReservation.State.STORED,
        )
        .first()
    )

    if reservation is None:

        return False

    cutoff = (
        timezone.now()
        - COMMUNITY_ORPHAN_AGE
    )

    if reservation.updated_at > cutoff:

        return False

    # Recheck references after obtaining the
    # reservation lock. Hidden posts are protected
    # exactly like published posts.
    if PostPhoto.objects.filter(
        reservation_id=reservation.pk,
    ).exists():

        return False

    mark_cleanup_required(
        reservation.pk
    )

    return True


def recover_community_orphans(
    *,
    execute=False,
    limit=DEFAULT_RECOVERY_LIMIT,
):

    require_autocommit()

    if type(execute) is not bool:

        raise ValidationError(
            "Execution mode must be a boolean."
        )

    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_RECOVERY_LIMIT
    ):

        raise ValidationError(
            "Recovery limit must be between 1 and 100."
        )

    candidates = list(
        eligible_community_orphans()
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )

    result = {
        "dry_run": not execute,
        "candidates": len(candidates),
        "scheduled": 0,
        "skipped": 0,
    }

    if not execute:

        return result

    for reservation_id in candidates:

        if schedule_stale_community_orphan(
            reservation_id
        ):

            result["scheduled"] += 1

        else:

            result["skipped"] += 1

    return result
