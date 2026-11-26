
"""Early request limits for DeCode chat and community."""

from django.http import JsonResponse
from django.urls import Resolver404, resolve


CHAT_REQUEST_LIMIT = 6_000_000
COMMUNITY_REQUEST_LIMIT = 21_000_000


def get_request_limit(request):

    if request.method != "POST":
        return None

    if request.content_type != "multipart/form-data":
        return None

    try:
        match = resolve(
            request.path_info,
            urlconf=getattr(request, "urlconf", None),
        )

    except Resolver404:
        return None

    if (
        "chat" in match.app_names
        and match.func.__name__ == "upload_attachment"
    ):
        return CHAT_REQUEST_LIMIT

    if (
        "community" in match.app_names
        and match.func.__name__ in {
            "create_post",
            "edit_post",
        }
    ):
        return COMMUNITY_REQUEST_LIMIT

    return None


def request_error(message, status):

    response = JsonResponse(
        {"error": message},
        status=status,
    )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response


class MediaRequestLimitsMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        limit = get_request_limit(request)

        if limit is None:
            return self.get_response(request)

        raw = request.META.get("CONTENT_LENGTH")

        if raw is None or raw == "":
            return request_error(
                "Upload request length is required.",
                411,
            )

        if (
            not isinstance(raw, str)
            or not raw.isascii()
            or not raw.isdigit()
            or len(raw) > 20
        ):
            return request_error(
                "Invalid upload request length.",
                400,
            )

        length = int(raw)

        if length > limit:
            return request_error(
                "Upload request is too large.",
                413,
            )

        return self.get_response(request)
