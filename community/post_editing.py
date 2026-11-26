import logging

from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from media_security.lifecycle import (
    require_autocommit,
    upload_managed_media,
)
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY, MAX_COMMUNITY_PHOTOS
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)
from media_security.validators import validate_community_photos

from .models import PostPhoto
from .photo_services import (
    bind_uploaded_photos,
    lock_owned_post,
    require_community_photo_writer,
    validate_managed_photos,
)
from .photo_uploads import schedule_unbound_community_cleanup
from .post_services import (
    normalize_post_content,
    normalize_post_uploads,
)


logger = logging.getLogger(__name__)


def normalize_photo_ids(values):

    if not isinstance(values, (list, tuple)):
        raise ValidationError("Invalid photograph identifiers.")

    if len(values) > MAX_COMMUNITY_PHOTOS:
        raise ValidationError("Too many photograph identifiers.")

    if any(
        type(value) is not int
        or not 0 < value <= 2**63 - 1
        for value in values
    ):
        raise ValidationError("Invalid photograph identifier.")

    if len(set(values)) != len(values):
        raise ValidationError("Duplicate photograph identifier.")

    return tuple(values)


def validate_edit_version(
    post,
    photos,
    expected_updated_at,
    expected_photo_ids,
):

    if (
        not isinstance(expected_updated_at, datetime)
        or timezone.is_naive(expected_updated_at)
    ):
        raise ValidationError("Invalid post revision.")

    if post.updated_at != expected_updated_at:
        raise ValidationError(
            "This post has changed. Reload it before editing."
        )

    actual_ids = {photo.pk for photo in photos}

    if actual_ids != set(expected_photo_ids):
        raise ValidationError(
            "The photographs have changed. Reload the post."
        )


def validate_edit_selection(
    photos,
    retained_photo_ids,
    new_count,
    content,
):

    actual_ids = {photo.pk for photo in photos}

    if not set(retained_photo_ids).issubset(actual_ids):
        raise ValidationError(
            "A selected photograph does not belong to this post."
        )

    final_count = len(retained_photo_ids) + new_count

    if final_count > MAX_COMMUNITY_PHOTOS:
        raise ValidationError(
            "A post cannot contain more than four photographs."
        )

    return normalize_post_content(
        content,
        has_photos=final_count > 0,
    )


@transaction.atomic
def check_edit_permission(
    *,
    user,
    post_id,
    content,
    retained_photo_ids,
    expected_updated_at,
    expected_photo_ids,
    new_count,
):

    current_user = require_community_photo_writer(user)

    post = lock_owned_post(current_user, post_id)

    photos = list(
        PostPhoto.objects.filter(post=post)
    )

    validate_edit_version(
        post,
        photos,
        expected_updated_at,
        expected_photo_ids,
    )

    validate_edit_selection(
        photos,
        retained_photo_ids,
        new_count,
        content,
    )

    return current_user


@transaction.atomic
def commit_post_edit(
    *,
    user,
    post_id,
    content,
    retained_photo_ids,
    expected_updated_at,
    expected_photo_ids,
    managed_photos,
):

    current_user = require_community_photo_writer(user)

    retained_photo_ids = normalize_photo_ids(
        retained_photo_ids
    )

    expected_photo_ids = normalize_photo_ids(
        expected_photo_ids
    )

    if not isinstance(managed_photos, (list, tuple)):
        raise ValidationError("Invalid managed photographs.")

    managed_photos = tuple(managed_photos)

    if managed_photos:
        managed_photos = validate_managed_photos(
            managed_photos
        )

    # Acquire the quota lock before reservation locks.
    acquire_quota_lock()

    post = lock_owned_post(current_user, post_id)

    photos = list(
        PostPhoto.objects.filter(post=post)
        .order_by("position", "pk")
    )

    validate_edit_version(
        post,
        photos,
        expected_updated_at,
        expected_photo_ids,
    )

    content = validate_edit_selection(
        photos,
        retained_photo_ids,
        len(managed_photos),
        content,
    )

    retained = set(retained_photo_ids)

    removed = [
        photo
        for photo in photos
        if photo.pk not in retained
    ]

    reservation_ids = {
        photo.reservation_id
        for photo in photos
    }

    reservation_ids.update(
        item.reservation_id
        for item in managed_photos
    )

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
            "A media reservation is unavailable."
        )

    for photo in photos:

        reservation = reservations[photo.reservation_id]

        if (
            reservation.owner_id != current_user.pk
            or reservation.scope != COMMUNITY
            or reservation.state != MediaReservation.State.STORED
        ):
            raise ValidationError(
                "An existing photograph is unavailable."
            )

    require_community_photo_writer(current_user)

    for photo in removed:

        reservation_id = photo.reservation_id

        photo.delete()

        mark_cleanup_required(reservation_id)

    if managed_photos:

        bind_uploaded_photos(
            user=current_user,
            post_id=post.pk,
            managed_photos=managed_photos,
        )

    expected_count = (
        len(retained_photo_ids)
        + len(managed_photos)
    )

    if post.photos.count() != expected_count:
        raise ValidationError(
            "The photograph update was incomplete."
        )

    post.content = content

    post.full_clean()

    post.save()

    require_community_photo_writer(current_user)

    return post


def edit_community_post(
    *,
    user,
    post_id,
    content,
    retained_photo_ids,
    expected_updated_at,
    expected_photo_ids,
    uploads=(),
):

    uploads = normalize_post_uploads(uploads)

    if uploads:
        require_autocommit()

    retained_photo_ids = normalize_photo_ids(
        retained_photo_ids
    )

    expected_photo_ids = normalize_photo_ids(
        expected_photo_ids
    )

    current_user = check_edit_permission(
        user=user,
        post_id=post_id,
        content=content,
        retained_photo_ids=retained_photo_ids,
        expected_updated_at=expected_updated_at,
        expected_photo_ids=expected_photo_ids,
        new_count=len(uploads),
    )

    if uploads:
        validate_community_photos(uploads)

    managed = []

    try:

        for upload in uploads:

            require_community_photo_writer(current_user)

            upload.seek(0)

            result = upload_managed_media(
                current_user,
                COMMUNITY,
                upload,
            )

            managed.append(result)

        return commit_post_edit(
            user=current_user,
            post_id=post_id,
            content=content,
            retained_photo_ids=retained_photo_ids,
            expected_updated_at=expected_updated_at,
            expected_photo_ids=expected_photo_ids,
            managed_photos=tuple(managed),
        )

    except Exception:

        for result in managed:

            try:

                schedule_unbound_community_cleanup(
                    owner_id=current_user.pk,
                    reservation_id=result.reservation_id,
                )

            except Exception as cleanup_error:

                logger.error(
                    "Post edit cleanup scheduling failed: %s",
                    type(cleanup_error).__name__,
                )

        raise
