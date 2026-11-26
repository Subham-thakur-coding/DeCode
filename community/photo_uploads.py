import logging
import uuid

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.db import transaction

from media_security.exceptions import MediaValidationError
from media_security.lifecycle import (
    require_autocommit,
    upload_managed_media,
)
from media_security.models import MediaReservation
from media_security.policy import (
    COMMUNITY,
    MAX_COMMUNITY_PHOTOS,
)
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)
from media_security.validators import (
    validate_community_photos,
)

from .models import PostPhoto
from .photo_services import (
    bind_uploaded_photos,
    lock_owned_post,
    require_community_photo_writer,
)


logger = logging.getLogger(__name__)


@transaction.atomic
def check_photo_upload_permission(
    *,
    user,
    post_id,
    count,
):

    if (
        type(count) is not int
        or not 1 <= count <= MAX_COMMUNITY_PHOTOS
    ):

        raise ValidationError(
            "Between one and four photographs are required."
        )

    current_user = require_community_photo_writer(
        user
    )

    post = lock_owned_post(
        current_user,
        post_id,
    )

    require_community_photo_writer(
        current_user
    )

    existing = PostPhoto.objects.filter(
        post=post,
    ).count()

    if existing + count > MAX_COMMUNITY_PHOTOS:

        raise ValidationError(
            "A post cannot contain more than four photographs."
        )

    return current_user


@transaction.atomic
def schedule_unbound_community_cleanup(
    *,
    owner_id,
    reservation_id,
):

    if not isinstance(
        reservation_id,
        uuid.UUID,
    ):

        raise ValidationError(
            "Invalid media reservation identifier."
        )

    acquire_quota_lock()

    reservation = (
        MediaReservation.objects
        .select_for_update()
        .filter(
            pk=reservation_id,
            owner_id=owner_id,
            scope=COMMUNITY,
        )
        .first()
    )

    if reservation is None:

        return False

    if reservation.state != (
        MediaReservation.State.STORED
    ):

        return False

    if PostPhoto.objects.filter(
        reservation_id=reservation.pk,
    ).exists():

        return False

    mark_cleanup_required(
        reservation.pk
    )

    return True


def upload_post_photos(
    *,
    user,
    post_id,
    uploads,
):

    require_autocommit()

    if not isinstance(
        uploads,
        (list, tuple),
    ):

        raise MediaValidationError(
            "Invalid photograph collection."
        )

    uploads = tuple(uploads)

    current_user = check_photo_upload_permission(
        user=user,
        post_id=post_id,
        count=len(uploads),
    )

    # Validate the complete batch before making any
    # remote storage request.
    validate_community_photos(uploads)

    current_user = check_photo_upload_permission(
        user=current_user,
        post_id=post_id,
        count=len(uploads),
    )

    managed = []

    try:

        for upload in uploads:

            require_community_photo_writer(
                current_user
            )

            upload.seek(0)

            # Revalidate original bytes through the
            # existing managed media lifecycle.
            result = upload_managed_media(
                current_user,
                COMMUNITY,
                upload,
            )

            managed.append(result)

        return bind_uploaded_photos(
            user=current_user,
            post_id=post_id,
            managed_photos=managed,
        )

    except Exception:

        for result in managed:

            try:

                schedule_unbound_community_cleanup(
                    owner_id=current_user.pk,
                    reservation_id=result.reservation_id,
                )

            except Exception as cleanup_error:

                # Preserve quota accounting and the
                # original upload exception.
                logger.error(
                    "Community cleanup scheduling failed: %s",
                    type(cleanup_error).__name__,
                )

        raise
