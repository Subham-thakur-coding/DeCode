import logging

from django.core.exceptions import ValidationError
from django.db import transaction

from media_security.lifecycle import (
    require_autocommit,
    upload_managed_media,
)
from media_security.policy import (
    COMMUNITY,
    MAX_COMMUNITY_PHOTOS,
)
from media_security.validators import (
    validate_community_photos,
)

from .models import CommunityPost
from .photo_services import (
    bind_uploaded_photos,
    require_community_photo_writer,
)
from .photo_uploads import (
    schedule_unbound_community_cleanup,
)


logger = logging.getLogger(__name__)



def normalize_post_content(
    content,
    *,
    has_photos=False,
):

    if not isinstance(content, str):
        raise ValidationError("Invalid post content.")

    content = content.strip()

    if len(content) > 5000:
        raise ValidationError(
            "Your post cannot exceed 5,000 characters."
        )

    if not content and has_photos is not True:
        raise ValidationError(
            "A post must contain text or photographs."
        )

    return content


def normalize_post_uploads(uploads):

    if not isinstance(uploads, (list, tuple)):
        raise ValidationError(
            "Invalid photograph collection."
        )

    uploads = tuple(uploads)

    if len(uploads) > MAX_COMMUNITY_PHOTOS:
        raise ValidationError(
            "A post cannot contain more than four photographs."
        )

    return uploads



@transaction.atomic
def publish_managed_post(
    *,
    user,
    content,
    managed_photos,
):

    current_user = require_community_photo_writer(user)

    if not isinstance(managed_photos, (list, tuple)):
        raise ValidationError(
            "Invalid managed photograph collection."
        )

    managed_photos = tuple(managed_photos)

    if managed_photos:
        from .photo_services import validate_managed_photos

        managed_photos = validate_managed_photos(
            managed_photos
        )

    content = normalize_post_content(
        content,
        has_photos=bool(managed_photos),
    )

    post = CommunityPost(
        author=current_user,
        content=content,
        status=CommunityPost.Status.PUBLISHED,
    )

    if not content:
        post._creating_with_photos = True

    try:
        post.save()
    finally:
        if hasattr(post, "_creating_with_photos"):
            del post._creating_with_photos

    if managed_photos:

        bind_uploaded_photos(
            user=current_user,
            post_id=post.pk,
            managed_photos=managed_photos,
        )

        if post.photos.count() != len(managed_photos):
            raise ValidationError(
                "Photograph binding was incomplete."
            )

    # Final validation cannot use the temporary permission.
    post.full_clean()

    require_community_photo_writer(current_user)

    return post


def create_community_post(
    *,
    user,
    content,
    uploads=(),
):

    uploads = normalize_post_uploads(uploads)

    # Remote storage operations must never run inside
    # an enclosing database transaction.
    # Text-only posts require no remote storage.
    if uploads:
        require_autocommit()

    current_user = require_community_photo_writer(user)

    content = normalize_post_content(
        content,
        has_photos=bool(uploads),
    )

    if uploads:
        validate_community_photos(uploads)

    current_user = require_community_photo_writer(
        current_user
    )

    managed = []

    try:

        for upload in uploads:

            require_community_photo_writer(
                current_user
            )

            upload.seek(0)

            result = upload_managed_media(
                current_user,
                COMMUNITY,
                upload,
            )

            managed.append(result)

        return publish_managed_post(
            user=current_user,
            content=content,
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
                    "Post creation cleanup scheduling failed: %s",
                    type(cleanup_error).__name__,
                )

        raise
