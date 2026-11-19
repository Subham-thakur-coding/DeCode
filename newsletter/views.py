
import logging

from hashlib import sha256

from django.conf import settings
from django.core.cache import cache
from django.http import (
    HttpResponse,
    HttpResponseNotAllowed,
)
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .forms import NewsletterSubscriptionForm
from .services import (
    InvalidNewsletterToken,
    unsubscribe_subscription,
)
from .workflows import (
    resend_with_outbox,
    subscribe_with_outbox,
    verify_with_outbox,
)


logger = logging.getLogger(__name__)

GENERIC_SUBSCRIPTION_MESSAGE = (
    "If this email address is eligible, "
    "a confirmation message will be sent."
)

GENERIC_RESEND_MESSAGE = (
    "If this email address has a pending subscription "
    "and is eligible for another verification email, "
    "a new confirmation message will be sent."
)


def _absolute_url(request, route_name, token):
    """
    Retained for compatibility with existing callers.

    Production newsletter links require HTTPS.
    The background worker builds links using the
    configured NEWSLETTER_PUBLIC_BASE_URL.
    """
    path = reverse(
        route_name,
        kwargs={"token": token},
    )

    url = request.build_absolute_uri(path)

    if not settings.DEBUG and not url.startswith("https://"):
        raise ValueError(
            "Newsletter links require HTTPS in production."
        )

    return url


def _rate_limited(request, action="subscribe"):
    """
    Basic per-IP request throttling.

    Production requires a shared cache backend.
    """
    remote_addr = request.META.get(
        "REMOTE_ADDR",
        "unknown",
    )

    identifier = sha256(
        remote_addr.encode("utf-8")
    ).hexdigest()

    key = f"newsletter:{action}:{identifier}"

    return not cache.add(
        key,
        "1",
        timeout=30,
    )


def _render_result(
    request,
    heading,
    message,
    status=200,
):
    response = render(
        request,
        "newsletter/result.html",
        {
            "heading": heading,
            "message": message,
        },
        status=status,
    )

    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"

    return response


@require_POST
@csrf_protect
def subscribe(request):
    """
    Register a newsletter subscription.

    The verification email is queued, not sent
    during the HTTP request.

    Existing subscription states are not disclosed.
    """
    form = NewsletterSubscriptionForm(request.POST)

    if not form.is_valid():
        return HttpResponse(
            "Please enter a valid email address.",
            status=400,
            content_type="text/plain; charset=utf-8",
        )

    try:
        limited = _rate_limited(request)
    except Exception:
        logger.exception(
            "Newsletter subscription throttle unavailable."
        )
        return HttpResponse(
            "Please try again later.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

    if limited:
        return HttpResponse(
            "Please wait before trying again.",
            status=429,
            content_type="text/plain; charset=utf-8",
        )

    try:
        subscribe_with_outbox(
            form.cleaned_data["email"]
        )
    except Exception:
        logger.exception(
            "Newsletter subscription processing failed."
        )

    response = HttpResponse(
        GENERIC_SUBSCRIPTION_MESSAGE,
        content_type="text/plain; charset=utf-8",
    )

    response["Cache-Control"] = "no-store"

    return response


@csrf_protect
def resend_verification(request):
    """
    GET:
        Display the resend verification form.

    POST:
        Queue a replacement verification email.

    Never reveal subscriber existence or status.
    """
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(
            ["GET", "POST"]
        )

    if request.method == "GET":
        response = render(
            request,
            "newsletter/resend.html",
            {
                "form": NewsletterSubscriptionForm(),
            },
        )

        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"

        return response

    form = NewsletterSubscriptionForm(request.POST)

    if not form.is_valid():
        response = render(
            request,
            "newsletter/resend.html",
            {
                "form": form,
            },
            status=400,
        )

        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"

        return response

    try:
        limited = _rate_limited(
            request,
            action="resend",
        )
    except Exception:
        logger.exception(
            "Newsletter resend throttle unavailable."
        )
        return HttpResponse(
            "Please try again later.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

    if limited:
        response = HttpResponse(
            "Please wait before trying again.",
            status=429,
            content_type="text/plain; charset=utf-8",
        )

        response["Cache-Control"] = "no-store"
        return response

    try:
        resend_with_outbox(
            form.cleaned_data["email"]
        )
    except Exception:
        logger.exception(
            "Newsletter resend processing failed."
        )

    return _render_result(
        request,
        heading="Verification request received",
        message=GENERIC_RESEND_MESSAGE,
    )


@csrf_protect
def verify(request, token):
    """
    GET:
        Display verification confirmation.

    POST:
        Activate a valid pending subscription and
        enqueue the welcome email atomically.
    """
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(
            ["GET", "POST"]
        )

    if request.method == "GET":
        response = render(
            request,
            "newsletter/verify.html",
            {
                "token": token,
            },
        )

        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"

        return response

    try:
        verify_with_outbox(token)

    except InvalidNewsletterToken:
        return _render_result(
            request,
            heading="Verification link unavailable",
            message=(
                "This verification link is invalid, "
                "expired, or has already been used."
            ),
            status=400,
        )

    except Exception:
        logger.exception(
            "Newsletter verification processing failed."
        )

        return _render_result(
            request,
            heading="Verification temporarily unavailable",
            message="Please try again later.",
            status=503,
        )

    return _render_result(
        request,
        heading="Subscription confirmed",
        message=(
            "Your email has been verified. "
            "Welcome to the NetVibe newsletter!"
        ),
    )


@csrf_protect
def unsubscribe(request, token):
    """
    GET:
        Display unsubscribe confirmation.

    POST:
        Unsubscribe an active subscriber.
    """
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(
            ["GET", "POST"]
        )

    if request.method == "GET":
        response = render(
            request,
            "newsletter/unsubscribe.html",
            {
                "token": token,
            },
        )

        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"

        return response

    try:
        unsubscribe_subscription(token)

    except InvalidNewsletterToken:
        return _render_result(
            request,
            heading="Unsubscribe link unavailable",
            message=(
                "This unsubscribe link is invalid "
                "or has already been used."
            ),
            status=400,
        )

    return _render_result(
        request,
        heading="Successfully unsubscribed",
        message=(
            "You will no longer receive "
            "NetVibe newsletter emails."
        ),
    )
