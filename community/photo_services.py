import re
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.policy import (
    COMMUNITY,
    MAX_COMMUNITY_FILE_BYTES,
    MAX_COMMUNITY_PHOTOS,
)
from media_security.storage import StoredMedia

from moderation.models import AccountRestriction
from moderation.restriction_services import is_feature_restricted

from .models import CommunityPost, PostPhoto


def require_community_photo_writer(user):
    """Check current account state and moderation restrictions."""

    if (
        not getattr(user, "is_authenticated", False)
        or not getattr(user, "pk", None)
    ):
        raise PermissionDenied("Authentication is required.")

    current_user = get_user_model().objects.filter(
        pk=user.pk,
        is_active=True,
    ).first()

    if current_user is None:
        raise PermissionDenied("An active account is required.")

    if is_feature_restricted(
        current_user,
        AccountRestriction.RestrictionType.COMMUNITY,
    ):
        raise PermissionDenied(
            "Your account is restricted from Community writes."
        )

    return current_user


def lock_owned_post(user, post_id):
    """Must be called inside the binding transaction."""

    if (
        type(post_id) is not int
        or not 0 < post_id <= 2**63 - 1
    ):
        raise ValidationError("Invalid post identifier.")

    post = CommunityPost.objects.select_for_update().filter(
        pk=post_id,
        author_id=user.pk,
        status=CommunityPost.Status.PUBLISHED,
    ).first()

    if post is None:
        raise PermissionDenied(
            "This post cannot be modified."
        )

    return post


def validate_managed_photos(managed_photos):
    """
    Accept internal managed upload results only.

    Never construct these results directly from HTTP request data.
    """

    if not isinstance(managed_photos, (list, tuple)):
        raise ValidationError("Invalid photograph collection.")

    if not 1 <= len(managed_photos) <= MAX_COMMUNITY_PHOTOS:
        raise ValidationError(
            "Between one and four photographs are required."
        )

    seen = set()

    for managed in managed_photos:

        if not isinstance(managed, ManagedMedia):
            raise ValidationError(
                "Managed upload result required."
            )

        if not isinstance(managed.reservation_id, uuid.UUID):
            raise ValidationError(
                "Invalid media reservation identifier."
            )

        if managed.reservation_id in seen:
            raise ValidationError(
                "Duplicate media reservation."
            )

        seen.add(managed.reservation_id)

        media = managed.media

        if not isinstance(media, StoredMedia):
            raise ValidationError(
                "Stored media metadata required."
            )

        if (
            media.scope != COMMUNITY
            or media.content_type != "image/webp"
            or media.is_image is not True
        ):
            raise ValidationError(
                "Sanitized Community photographs are required."
            )

        if (
            type(media.size) is not int
            or not 0 < media.size <= MAX_COMMUNITY_FILE_BYTES
        ):
            raise ValidationError("Invalid photograph size.")

        if not isinstance(media.sha256, str):
            raise ValidationError("Invalid photograph digest.")

        if not re.fullmatch(
            "[a-f0-9]{64}",
            media.sha256,
        ):
            raise ValidationError("Invalid photograph digest.")

        if not isinstance(media.key, str):
            raise ValidationError("Invalid storage key.")

        if not re.fullmatch(
            "community/[a-f0-9]{32}[.]webp",
            media.key,
        ):
            raise ValidationError("Invalid storage key.")

        if not isinstance(media.filename, str):
            raise ValidationError("Invalid photograph filename.")

        if (
            not re.fullmatch(
                "[A-Za-z0-9._ -]{1,150}",
                media.filename,
            )
            or media.filename != media.filename.strip(" .")
            or not media.filename.lower().endswith(".webp")
        ):
            raise ValidationError("Invalid photograph filename.")

    return tuple(managed_photos)


@transaction.atomic
def bind_uploaded_photos(*, user, post_id, managed_photos):
    """
    Bind an entire batch or roll back every binding.

    Lock order:
        CommunityPost -> MediaReservation (ordered by UUID).

    This service performs no remote storage operations.
    """

    current_user = require_community_photo_writer(user)

    photos = validate_managed_photos(managed_photos)

    post = lock_owned_post(current_user, post_id)

    require_community_photo_writer(current_user)

    occupied = set(
        PostPhoto.objects.filter(post=post).values_list(
            "position",
            flat=True,
        )
    )

    available = [
        position
        for position in range(1, MAX_COMMUNITY_PHOTOS + 1)
        if position not in occupied
    ]

    if len(photos) > len(available):
        raise ValidationError(
            "A post cannot contain more than four photographs."
        )

    reservation_ids = [
        item.reservation_id for item in photos
    ]

    reservations = {
        reservation.pk: reservation
        for reservation in (
            MediaReservation.objects.select_for_update()
            .filter(pk__in=reservation_ids)
            .order_by("pk")
        )
    }

    if len(reservations) != len(reservation_ids):
        raise ValidationError(
            "A media reservation is unavailable."
        )

    if PostPhoto.objects.filter(
        reservation_id__in=reservation_ids
    ).exists():
        raise ValidationError(
            "A photograph is already attached to a post."
        )

    created = []

    for managed, position in zip(photos, available):

        reservation = reservations[managed.reservation_id]
        media = managed.media

        if reservation.owner_id != current_user.pk:
            raise PermissionDenied(
                "Media ownership does not match."
            )

        if (
            reservation.scope != COMMUNITY
            or reservation.state != MediaReservation.State.STORED
            or reservation.object_key != media.key
            or reservation.size != media.size
        ):
            raise ValidationError(
                "Stored media does not match its reservation."
            )

        photo = PostPhoto.objects.create(
            post=post,
            reservation=reservation,
            position=position,
            filename=media.filename,
            content_type=media.content_type,
            size=media.size,
            sha256=media.sha256,
        )

        created.append(photo)

    return tuple(created)
