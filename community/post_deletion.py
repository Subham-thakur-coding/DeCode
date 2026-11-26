from django.core.exceptions import ValidationError
from django.db import transaction

from media_security.models import MediaReservation
from media_security.policy import COMMUNITY
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)

from .models import PostPhoto
from .photo_services import (
    lock_owned_post,
    require_community_photo_writer,
)


@transaction.atomic
def delete_community_post(*, user, post_id):

    current_user = require_community_photo_writer(user)

    acquire_quota_lock()

    post = lock_owned_post(current_user, post_id)

    photos = list(
        PostPhoto.objects.filter(post=post)
        .order_by("pk")
    )

    reservation_ids = [
        photo.reservation_id
        for photo in photos
    ]

    reservations = {
        item.pk: item
        for item in (
            MediaReservation.objects.select_for_update()
            .filter(pk__in=reservation_ids)
            .order_by("pk")
        )
    }

    if len(reservations) != len(reservation_ids):
        raise ValidationError(
            "A photograph reservation is unavailable."
        )

    for photo in photos:

        reservation = reservations[photo.reservation_id]

        if (
            reservation.owner_id != current_user.pk
            or reservation.scope != COMMUNITY
            or reservation.state != MediaReservation.State.STORED
        ):
            raise ValidationError(
                "A photograph reservation is invalid."
            )

    require_community_photo_writer(current_user)

    for photo in photos:

        reservation_id = photo.reservation_id

        photo.delete()

        mark_cleanup_required(reservation_id)

    deleted_id = post.pk

    post.delete()

    return deleted_id
