import json

from functools import wraps

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .comment_interactions import (
    create_gif_comment,
    toggle_comment_like,
)
from .models import PostComment
from .klipy import verify_selection_token


def response(payload, status=200):

    result = JsonResponse(
        payload,
        status=status,
    )

    result["Cache-Control"] = "private, no-store"

    result["X-Content-Type-Options"] = "nosniff"

    return result


def comment_api(view):

    @wraps(view)
    def wrapped(request, *args, **kwargs):

        if (
            not request.user.is_authenticated
            or not request.user.is_active
        ):

            return response(
                {
                    "success": False,
                    "error": "Authentication required.",
                },
                status=401,
            )

        try:

            return view(request, *args, **kwargs)

        except PermissionDenied:

            return response(
                {
                    "success": False,
                    "error": "Community interaction is restricted.",
                },
                status=403,
            )

        except Http404:

            return response(
                {
                    "success": False,
                    "error": "Content not found.",
                },
                status=404,
            )

        except ValidationError:

            return response(
                {
                    "success": False,
                    "error": "Invalid comment interaction.",
                },
                status=400,
            )

    return wrapped


@require_POST
@csrf_protect
@comment_api
def comment_like(request, comment_id):

    result = toggle_comment_like(
        user=request.user,
        comment_id=comment_id,
    )

    return response({
        "success": True,
        **result,
    })


@require_POST
@csrf_protect
@comment_api
def gif_comment(request, post_id):

    if request.content_type != "application/json":

        raise ValidationError("JSON required.")

    try:

        declared_length = int(
            request.META.get("CONTENT_LENGTH") or 0
        )

    except (ValueError, TypeError):

        raise ValidationError("Invalid request size.")

    if not 0 <= declared_length <= 16384:

        raise ValidationError("Request too large.")

    raw = request.body

    if len(raw) > 16384:

        raise ValidationError("Request too large.")

    try:

        data = json.loads(raw.decode("utf-8"))

    except (ValueError, UnicodeError, RecursionError):

        raise ValidationError("Invalid JSON.")

    if (
        not isinstance(data, dict)
        or set(data) - {"gif_url", "content", "selection_token"}
    ):

        raise ValidationError("Invalid comment fields.")

    verify_selection_token(
        user=request.user,
        gif_url=data.get("gif_url"),
        token=data.get("selection_token"),
    )

    comment = create_gif_comment(
        user=request.user,
        post_id=post_id,
        gif_url=data.get("gif_url"),
        content=data.get("content", ""),
    )

    profile = getattr(
        comment.author,
        "developer_profile",
        None,
    )

    author_name = (
        (getattr(comment.author, "full_name", "") or "").strip()
        or getattr(profile, "username", "")
        or comment.author.email
    )

    return response(
        {
            "success": True,
            "comment": {
                "id": comment.pk,
                "content": comment.content,
                "gif_url": comment.gif_url,
                "author_name": author_name,
                "author_username": getattr(
                    profile,
                    "username",
                    "",
                ),
                "created_at": comment.created_at.isoformat(),
                "can_delete": True,
                "liked": False,
                "like_count": 0,
            },
            "comment_count": PostComment.objects.filter(
                post_id=post_id,
                status=PostComment.Status.PUBLISHED,
            ).count(),
        },
        status=201,
    )
