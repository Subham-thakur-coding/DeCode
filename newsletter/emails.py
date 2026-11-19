
import logging
import math

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import (
    EmailMultiAlternatives,
    get_connection,
)
from django.utils.html import escape


logger = logging.getLogger(__name__)

DEFAULT_EMAIL_TIMEOUT = 30
MAX_EMAIL_TIMEOUT = 120


class NewsletterEmailError(Exception):
    """Raised when a newsletter email cannot be delivered."""


def _email_timeout():
    """
    Return a validated timeout in seconds.

    Keep network operations bounded so they do not
    normally exceed the outbox processing lease.

    This is a connection/socket timeout, not a
    guaranteed deadline for the entire SMTP operation.
    """
    value = getattr(
        settings,
        "NEWSLETTER_EMAIL_TIMEOUT",
        DEFAULT_EMAIL_TIMEOUT,
    )

    if isinstance(value, bool):
        raise ImproperlyConfigured(
            "NEWSLETTER_EMAIL_TIMEOUT must be a number."
        )

    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise ImproperlyConfigured(
            "NEWSLETTER_EMAIL_TIMEOUT must be a number."
        ) from exc

    if (
        not math.isfinite(timeout)
        or timeout <= 0
        or timeout > MAX_EMAIL_TIMEOUT
    ):
        raise ImproperlyConfigured(
            "NEWSLETTER_EMAIL_TIMEOUT must be greater "
            "than zero and no greater than 120 seconds."
        )

    return timeout


def _send_newsletter_email(
    *,
    subject,
    recipient,
    text_body,
    html_body,
):
    """
    Send a multipart email through Django's configured
    email backend.

    Use a bounded connection timeout.

    Never log recipient addresses, tokens, or secret URLs.
    """
    timeout = _email_timeout()

    try:
        connection = get_connection(
            fail_silently=False,
            timeout=timeout,
        )

        message = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
            connection=connection,
        )

        message.attach_alternative(
            html_body,
            "text/html",
        )

        sent_count = message.send(
            fail_silently=False
        )

    except Exception as exc:
        logger.warning(
            "Newsletter email delivery attempt failed."
        )

        raise NewsletterEmailError(
            "Unable to send newsletter email."
        ) from exc

    if sent_count != 1:
        raise NewsletterEmailError(
            "Email backend did not confirm sending."
        )

    return True


def send_verification_email(
    *,
    subscriber,
    verification_url,
):
    """
    Send an email verification link to a pending
    newsletter subscriber.

    The caller must supply an absolute HTTPS URL
    in production.
    """
    if not subscriber.is_verification_token_valid:
        raise NewsletterEmailError(
            "Subscriber is not eligible for verification."
        )

    if not verification_url.startswith(
        ("https://", "http://")
    ):
        raise ValueError(
            "Verification URL must be absolute."
        )

    subject = "Confirm your NetVibe newsletter subscription"

    text_body = (
        "Welcome to the NetVibe ecosystem!\n\n"
        "Please confirm your email address to subscribe "
        "to our newsletter.\n\n"
        f"Confirm your subscription:\n{verification_url}\n\n"
        "This verification link expires after 24 hours.\n\n"
        "If you did not request this subscription, "
        "you can safely ignore this message.\n\n"
        "NetVibe\n"
        "Connect. Collaborate. Create."
    )

    safe_url = escape(verification_url)

    html_body = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport"
              content="width=device-width, initial-scale=1.0">
    </head>
    <body style="
        margin:0;
        padding:32px 16px;
        background:#080D19;
        color:#E5E7EB;
        font-family:Arial,sans-serif;
    ">
        <div style="
            max-width:560px;
            margin:0 auto;
            padding:32px;
            background:#111827;
            border:1px solid #263247;
            border-radius:16px;
        ">
            <h1 style="
                margin:0 0 20px;
                color:#FFFFFF;
                font-size:28px;
            ">
                NetVibe
            </h1>

            <h2 style="
                color:#FFFFFF;
                font-size:22px;
            ">
                Confirm your subscription
            </h2>

            <p style="line-height:1.7;">
                Welcome to the NetVibe ecosystem!
                Please confirm your email address
                to receive our newsletter.
            </p>

            <p style="margin:32px 0;">
                <a href="{safe_url}" style="
                    display:inline-block;
                    padding:14px 22px;
                    border-radius:10px;
                    background:#6366F1;
                    color:#FFFFFF;
                    text-decoration:none;
                    font-weight:bold;
                ">
                    Confirm subscription
                </a>
            </p>

            <p style="
                color:#9CA3AF;
                font-size:13px;
                line-height:1.7;
            ">
                This link expires after 24 hours.
                If you did not request this,
                simply ignore this email.
            </p>

            <p style="
                margin-top:28px;
                color:#9CA3AF;
                font-size:13px;
            ">
                Connect. Collaborate. Create.
            </p>
        </div>
    </body>
    </html>
    """

    return _send_newsletter_email(
        subject=subject,
        recipient=subscriber.email,
        text_body=text_body,
        html_body=html_body,
    )


def send_welcome_email(
    *,
    subscriber,
    unsubscribe_url,
):
    """
    Send a welcome message after successful
    subscription verification.
    """
    if not subscriber.is_verified:
        raise NewsletterEmailError(
            "Subscriber must be verified."
        )

    if not unsubscribe_url.startswith(
        ("https://", "http://")
    ):
        raise ValueError(
            "Unsubscribe URL must be absolute."
        )

    subject = "Welcome to the NetVibe newsletter"

    text_body = (
        "Your email address has been verified!\n\n"
        "You are now subscribed to the NetVibe newsletter.\n\n"
        "We'll share ecosystem updates, developer news, "
        "and product announcements.\n\n"
        f"Manage your subscription:\n{unsubscribe_url}\n\n"
        "NetVibe\n"
        "Connect. Collaborate. Create."
    )

    safe_url = escape(unsubscribe_url)

    html_body = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
    </head>
    <body style="
        margin:0;
        padding:32px 16px;
        background:#080D19;
        color:#E5E7EB;
        font-family:Arial,sans-serif;
    ">
        <div style="
            max-width:560px;
            margin:0 auto;
            padding:32px;
            background:#111827;
            border:1px solid #263247;
            border-radius:16px;
        ">
            <h1 style="color:#FFFFFF;">
                Welcome to NetVibe!
            </h1>

            <p style="line-height:1.7;">
                Your email address has been verified.
                You're now subscribed to the
                NetVibe ecosystem newsletter.
            </p>

            <p style="line-height:1.7;">
                Look forward to developer updates,
                product announcements, and more.
            </p>

            <p style="
                margin-top:32px;
                font-size:13px;
                color:#9CA3AF;
            ">
                <a href="{safe_url}"
                   style="color:#67E8F9;">
                    Unsubscribe
                </a>
            </p>

            <p style="
                color:#9CA3AF;
                font-size:13px;
            ">
                Connect. Collaborate. Create.
            </p>
        </div>
    </body>
    </html>
    """

    return _send_newsletter_email(
        subject=subject,
        recipient=subscriber.email,
        text_body=text_body,
        html_body=html_body,
    )
