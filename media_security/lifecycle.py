from dataclasses import dataclass
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from .exceptions import MediaStorageError
from .budget_enforcement import (
    authorize_cleanup_request,
    authorize_upload_request,
)
from .models import MediaReservation
from .policy import CHAT
from .quotas import reserve_upload
from .storage import R2MediaStorage, StoredMedia
from .validators import validate_upload


MIN_PHYSICAL_CLEANUP_AGE_MINUTES = 15


@dataclass(frozen=True, slots=True)
class ManagedMedia:
    reservation_id: object
    media: StoredMedia


def require_autocommit():
    if (
        connection.in_atomic_block
        or not connection.get_autocommit()
    ):
        raise MediaStorageError(
            "Media lifecycle requires an independent "
            "database transaction."
        )


def has_protected_reference(reservation):

    if reservation.scope == CHAT:

        from chat.models import MessageAttachment

        return MessageAttachment.objects.filter(
            reservation_id=reservation.pk,
            deleted_at__isnull=True,
        ).exists()

    if reservation.scope == "COMMUNITY":

        from community.models import PostPhoto

        return PostPhoto.objects.filter(
            reservation_id=reservation.pk,
        ).exists()

    return True


def cleanup_media(reservation_id):

    require_autocommit()

    # Avoid charging obviously ineligible cleanup attempts.
    candidate = MediaReservation.objects.get(
        pk=reservation_id
    )

    if candidate.state == MediaReservation.State.RELEASED:
        return True

    if candidate.state != MediaReservation.State.CLEANUP:
        return False

    cutoff = timezone.now() - timedelta(
        minutes=MIN_PHYSICAL_CLEANUP_AGE_MINUTES
    )

    if candidate.updated_at > cutoff:
        return False

    if has_protected_reference(candidate):
        return False

    # Commit the request allowance before acquiring
    # the ownership lock or performing remote operations.
    try:

        authorize_cleanup_request()

    except MediaStorageError:

        return False

    # Existing locked eligibility checks remain mandatory.

    with transaction.atomic():

        reservation = (
            MediaReservation.objects
            .select_for_update()
            .get(pk=reservation_id)
        )

        if reservation.state == (
            MediaReservation.State.RELEASED
        ):
            return True

        if reservation.state != (
            MediaReservation.State.CLEANUP
        ):
            return False

        cutoff = timezone.now() - timedelta(
            minutes=MIN_PHYSICAL_CLEANUP_AGE_MINUTES
        )

        if reservation.updated_at > cutoff:
            return False

        if has_protected_reference(reservation):
            return False

        try:

            storage = R2MediaStorage(
                reservation.scope
            )

            storage.delete(
                reservation.object_key
            )

            if not storage.confirm_deleted(
                reservation.object_key
            ):
                return False

        except MediaStorageError:
            return False

        reservation.state = (
            MediaReservation.State.RELEASED
        )

        reservation.save(
            update_fields=[
                "state",
                "updated_at",
            ]
        )

        return True


def claim_upload_attempt(
    reservation_id,
    validated,
):
    """Commit a one-time claim before remote storage access."""

    require_autocommit()

    from django.utils import timezone

    with transaction.atomic():

        reservation = (
            MediaReservation.objects
            .select_for_update()
            .get(pk=reservation_id)
        )

        if reservation.state != (
            MediaReservation.State.RESERVED
        ):
            raise MediaStorageError(
                "Media reservation is no longer available."
            )

        if reservation.upload_attempted_at is not None:
            raise MediaStorageError(
                "This media reservation has already "
                "been attempted."
            )

        if reservation.size != validated.size:
            raise MediaStorageError(
                "Reserved storage size mismatch."
            )

        if has_protected_reference(reservation):
            raise MediaStorageError(
                "Media reservation is already referenced."
            )

        reservation.upload_attempted_at = timezone.now()

        reservation.save(
            update_fields=[
                "upload_attempted_at",
                "updated_at",
            ]
        )


def cancel_unused_reservation(reservation_id):
    """Release only a reservation that has never been claimed."""

    require_autocommit()

    with transaction.atomic():

        reservation = (
            MediaReservation.objects
            .select_for_update()
            .get(pk=reservation_id)
        )

        if reservation.state != (
            MediaReservation.State.RESERVED
        ):
            return False

        if reservation.upload_attempted_at is not None:
            return False

        if has_protected_reference(reservation):
            return False

        reservation.state = (
            MediaReservation.State.RELEASED
        )

        reservation.save(
            update_fields=[
                "state",
                "updated_at",
            ]
        )

        return True


def store_reserved_media(
    reservation_id,
    validated,
    storage,
):

    require_autocommit()

    try:

        authorize_upload_request()

    except MediaStorageError:

        # No remote upload has been started by this call.
        # The locked cancellation must still reject any
        # reservation already claimed by another caller.
        cancel_unused_reservation(reservation_id)

        raise

    claim_upload_attempt(
        reservation_id,
        validated,
    )

    with transaction.atomic():

        reservation = (
            MediaReservation.objects
            .select_for_update()
            .get(pk=reservation_id)
        )

        if reservation.state != (
            MediaReservation.State.RESERVED
        ):
            raise MediaStorageError(
                "Media reservation is no longer available."
            )

        if reservation.size != validated.size:
            raise MediaStorageError(
                "Reserved storage size mismatch."
            )

        if has_protected_reference(reservation):
            raise MediaStorageError(
                "Media reservation is already referenced."
            )

        # The reservation row remains locked throughout
        # this remote upload and the state transition.
        #
        # Never acquire the global quota lock here.
        # Quota operations use global-lock-first ordering.
        #
        # RESERVED and STORED both count against quotas.

        stored = storage.upload(
            validated,
            object_key=reservation.object_key,
        )

        if stored.key != reservation.object_key:
            raise MediaStorageError(
                "Reserved storage key mismatch."
            )

        if stored.size != reservation.size:
            raise MediaStorageError(
                "Reserved storage size mismatch."
            )

        reservation.state = (
            MediaReservation.State.STORED
        )

        reservation.save(
            update_fields=[
                "state",
                "updated_at",
            ]
        )

        return ManagedMedia(
            reservation_id=reservation.pk,
            media=stored,
        )


def upload_managed_media(owner, scope, upload):

    require_autocommit()

    validated = validate_upload(
        upload,
        scope,
    )

    storage = R2MediaStorage(scope)

    reservation = reserve_upload(
        owner,
        scope,
        validated,
    )

    # The reservation is committed before remote I/O.
    # If the remote outcome is uncertain, it remains
    # RESERVED and continues counting against quotas.

    return store_reserved_media(
        reservation.pk,
        validated,
        storage,
    )
