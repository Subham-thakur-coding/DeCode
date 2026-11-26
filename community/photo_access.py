from django.http import Http404

from media_security.models import MediaReservation
from media_security.budget_enforcement import (
    authorize_signed_url_request,
)
from media_security.policy import (
    COMMUNITY,
    SIGNED_URL_TTL_SECONDS,
)
from media_security.storage import R2MediaStorage

from .models import CommunityPost, PostPhoto


def get_public_photo(*, photo_id):

    if (
        type(photo_id) is not int
        or not 0 < photo_id <= 2**63 - 1
    ):
        raise Http404("Photograph not found.")

    photo = (
        PostPhoto.objects.select_related(
            "post",
            "reservation",
        )
        .filter(
            pk=photo_id,
            post__status=CommunityPost.Status.PUBLISHED,
            reservation__scope=COMMUNITY,
            reservation__state=MediaReservation.State.STORED,
            content_type="image/webp",
        )
        .first()
    )

    if photo is None:
        raise Http404("Photograph not found.")

    if (
        photo.reservation.owner_id != photo.post.author_id
        or photo.reservation.size != photo.size
    ):
        raise Http404("Photograph not found.")

    return photo


def authorize_public_photo(*, photo_id):

    photo = get_public_photo(photo_id=photo_id)

    authorize_signed_url_request()

    storage = R2MediaStorage(COMMUNITY)

    url = storage.signed_image_url(
        photo.reservation.object_key
    )

    return {
        "photo_id": photo.pk,
        "preview_url": url,
        "expires_in": SIGNED_URL_TTL_SECONDS,
    }
