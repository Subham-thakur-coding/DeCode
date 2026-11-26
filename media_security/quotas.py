import uuid

from datetime import timedelta

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .exceptions import MediaSecurityError
from .models import MediaQuotaLock, MediaReservation
from .policy import (
    CHAT,
    COMMUNITY,
    MAX_CHAT_FILE_BYTES,
    MAX_COMMUNITY_FILE_BYTES,
    MAX_TOTAL_STORAGE_BYTES,
)
from .validators import ValidatedMedia


MAX_USER_STORAGE_BYTES = 100_000_000
MAX_UPLOADS_PER_MINUTE = 10
MAX_UPLOADS_PER_DAY = 100


class MediaQuotaError(MediaSecurityError):
    pass


ACTIVE_STATES = (
    MediaReservation.State.RESERVED,
    MediaReservation.State.STORED,
    MediaReservation.State.CLEANUP,
)


def acquire_quota_lock():
    MediaQuotaLock.objects.get_or_create(pk=1)

    return (
        MediaQuotaLock.objects
        .select_for_update()
        .get(pk=1)
    )


def total_bytes(queryset):
    return queryset.aggregate(
        total=Sum("size")
    )["total"] or 0


@transaction.atomic
def reserve_upload(owner, scope, media):

    if (
        not getattr(owner, "is_authenticated", False)
        or not getattr(owner, "is_active", False)
        or not getattr(owner, "pk", None)
    ):
        raise MediaQuotaError(
            "An active account is required."
        )

    if scope not in (CHAT, COMMUNITY):
        raise MediaQuotaError(
            "Invalid media scope."
        )

    if not isinstance(media, ValidatedMedia):
        raise MediaQuotaError(
            "Validated media is required."
        )

    limit = (
        MAX_CHAT_FILE_BYTES
        if scope == CHAT
        else MAX_COMMUNITY_FILE_BYTES
    )

    if (
        media.size <= 0
        or media.size > limit
        or media.size != len(media.content)
    ):
        raise MediaQuotaError(
            "Invalid media size."
        )

    allowed_extensions = (
        {".webp", ".pdf", ".txt"}
        if scope == CHAT
        else {".webp"}
    )

    if media.extension not in allowed_extensions:
        raise MediaQuotaError(
            "Invalid media extension."
        )

    acquire_quota_lock()

    now = timezone.now()

    active = MediaReservation.objects.filter(
        state__in=ACTIVE_STATES,
    )

    user_active = active.filter(owner=owner)

    if (
        total_bytes(active) + media.size
        > MAX_TOTAL_STORAGE_BYTES
    ):
        raise MediaQuotaError(
            "Platform media storage is full."
        )

    if (
        total_bytes(user_active) + media.size
        > MAX_USER_STORAGE_BYTES
    ):
        raise MediaQuotaError(
            "Your media storage quota is full."
        )

    history = MediaReservation.objects.filter(
        owner=owner,
    )

    if history.filter(
        created_at__gte=now - timedelta(minutes=1)
    ).count() >= MAX_UPLOADS_PER_MINUTE:
        raise MediaQuotaError(
            "Too many uploads. Please wait a minute."
        )

    if history.filter(
        created_at__gte=now - timedelta(days=1)
    ).count() >= MAX_UPLOADS_PER_DAY:
        raise MediaQuotaError(
            "Your daily upload limit has been reached."
        )

    return MediaReservation.objects.create(
        owner=owner,
        scope=scope,
        size=media.size,
        object_key=(
            f"{scope.lower()}/"
            f"{uuid.uuid4().hex}"
            f"{media.extension}"
        ),
    )


@transaction.atomic
def mark_stored(reservation_id):
    acquire_quota_lock()

    reservation = (
        MediaReservation.objects
        .select_for_update()
        .get(pk=reservation_id)
    )

    if reservation.state != (
        MediaReservation.State.RESERVED
    ):
        raise MediaQuotaError(
            "Invalid storage state transition."
        )

    reservation.state = (
        MediaReservation.State.STORED
    )

    reservation.save(
        update_fields=["state", "updated_at"]
    )

    return reservation


@transaction.atomic
def mark_cleanup_required(reservation_id):
    acquire_quota_lock()

    reservation = (
        MediaReservation.objects
        .select_for_update()
        .get(pk=reservation_id)
    )

    if reservation.state not in (
        MediaReservation.State.STORED,
        MediaReservation.State.CLEANUP,
    ):
        raise MediaQuotaError(
            "Only stored media may enter ordinary cleanup."
        )

    if reservation.state == MediaReservation.State.CLEANUP:
        return reservation

    reservation.state = (
        MediaReservation.State.CLEANUP
    )

    reservation.save(
        update_fields=["state", "updated_at"]
    )

    return reservation


def release_after_confirmed_deletion(reservation_id):
    """Reject legacy release calls without storage confirmation."""

    raise MediaQuotaError(
        "Direct quota release is disabled. "
        "Use the managed media cleanup service."
    )


def storage_usage(owner=None):

    queryset = MediaReservation.objects.filter(
        state__in=ACTIVE_STATES
    )

    if owner is not None:
        queryset = queryset.filter(owner=owner)

    return total_bytes(queryset)
