from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .comment_api import comment_api, response
from .klipy import KlipyUnavailable, fetch_gifs
from .gif_rate_limits import (
    GifRateLimitExceeded,
    consume_request_budget,
)
from .photo_services import require_community_photo_writer


@transaction.non_atomic_requests
@require_POST
@csrf_protect
@comment_api
def gif_search(request):
    user = require_community_photo_writer(request.user)

    if request.content_type != "application/x-www-form-urlencoded":
        raise ValidationError("Invalid GIF search request.")

    try:
        length = int(
            request.META.get("CONTENT_LENGTH") or 0
        )

    except (ValueError, TypeError):
        raise ValidationError("Invalid request size.") from None

    if not 0 <= length <= 2048:
        raise ValidationError("Invalid request size.")

    if len(request.body) > 2048:
        raise ValidationError("Invalid request size.")

    if set(request.POST) - {
        "mode",
        "query",
        "csrfmiddlewaretoken",
    }:
        raise ValidationError("Invalid GIF search fields.")

    modes = request.POST.getlist("mode")
    queries = request.POST.getlist("query")

    if len(modes) != 1 or len(queries) > 1:
        raise ValidationError("Invalid GIF search fields.")

    mode = modes[0]
    query = queries[0].strip() if queries else ""

    if mode not in {"trending", "search"}:
        raise ValidationError("Invalid GIF search mode.")

    if len(query) > 80:
        raise ValidationError("GIF search query is too long.")

    if any(ord(character) < 32 for character in query):
        raise ValidationError("Invalid GIF search query.")

    if mode == "search" and not query:
        raise ValidationError("Enter a GIF search term.")

    if mode == "trending" and query:
        raise ValidationError("Invalid trending request.")

    try:
        consume_request_budget(user)

        results = fetch_gifs(
            user=user,
            mode=mode,
            query=query,
        )

    except GifRateLimitExceeded:
        return response(
            {
                "success": False,
                "error": (
                    "GIF search limit reached. "
                    "Please try again later."
                ),
            },
            status=429,
        )

    except KlipyUnavailable:
        return response(
            {
                "success": False,
                "error": (
                    "GIF search is temporarily unavailable. "
                    "You can still post text comments."
                ),
            },
            status=503,
        )

    return response({
        "success": True,
        "provider": "KLIPY",
        "results": results,
    })
