
"""
DeCode developer avatar delivery.

Serves avatars associated with active developer profiles.

Public developer avatars may be viewed anonymously.

The endpoint does not accept arbitrary storage filenames
or Appwrite file identifiers.

Storage failures are handled without exposing internal
Appwrite information to visitors.
"""

import logging
import mimetypes

from django.http import (
    FileResponse,
    Http404,
    HttpResponse,
)
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

from config.appwrite_client import AppwriteAPIError

from .models import DeveloperProfile


logger = logging.getLogger(__name__)


ALLOWED_AVATAR_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
}


@require_GET
def developer_avatar(request, username):
    """
    Deliver the avatar assigned to an active developer.

    Anonymous visitors may view active developer avatars.

    The avatar filename is obtained from the database,
    never directly from the request.

    Missing files return 404.

    Temporary storage failures return 503 without
    exposing backend details.
    """

    profile = get_object_or_404(
        DeveloperProfile.objects.select_related("user"),
        username=username,
        user__is_active=True,
    )

    if not profile.avatar:
        raise Http404("Avatar not found.")

    content_type, _ = mimetypes.guess_type(
        profile.avatar.name
    )

    if content_type not in ALLOWED_AVATAR_CONTENT_TYPES:
        raise Http404("Unsupported avatar type.")

    try:
        avatar_file = profile.avatar.storage.open(
            profile.avatar.name,
            mode="rb",
        )

    except FileNotFoundError as exc:
        raise Http404("Avatar not found.") from exc

    except AppwriteAPIError:
        logger.exception(
            "Appwrite avatar retrieval failed for profile %s.",
            profile.pk,
        )

        response = HttpResponse(
            "Avatar temporarily unavailable.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

        response["Cache-Control"] = "no-store"
        response["Retry-After"] = "60"

        return response

    except OSError:
        logger.exception(
            "Avatar storage read failed for profile %s.",
            profile.pk,
        )

        response = HttpResponse(
            "Avatar temporarily unavailable.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

        response["Cache-Control"] = "no-store"
        response["Retry-After"] = "60"

        return response

    response = FileResponse(
        avatar_file,
        content_type=content_type,
    )

    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "public, max-age=300"
    response["Content-Disposition"] = "inline"

    return response
