
import hashlib
import logging

from django.core.cache import cache
from django.db import transaction

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .outbox import enqueue_newsletter_email
from .services import (
    InvalidNewsletterToken,
    RESEND_COOLDOWN_SECONDS,
    normalize_subscriber_email,
)


logger = logging.getLogger(__name__)


def _cooldown_key(email):
    digest = hashlib.sha256(
        email.encode("utf-8")
    ).hexdigest()

    return f"newsletter:verification-resend:{digest}"


def subscribe_with_outbox(email):
    """
    Create a subscription and its verification job
    in one transaction.

    Existing subscriptions are not modified.

    Returns (subscriber, job_created).
    """
    normalized = normalize_subscriber_email(email)

    with transaction.atomic():
        subscriber, created = (
            NewsletterSubscriber.objects.get_or_create(
                email=normalized,
            )
        )

        if not created:
            return subscriber, False

        _, job_created = enqueue_newsletter_email(
            subscriber,
            NewsletterEmailOutbox.Kind.VERIFICATION,
        )

        return subscriber, job_created


def resend_with_outbox(email):
    """
    Rotate a pending verification token and enqueue
    its replacement email atomically.

    The shared-cache cooldown is acquired before
    entering the database transaction.

    Returns (subscriber, queued).
    """
    normalized = normalize_subscriber_email(email)

    cooldown_key = _cooldown_key(normalized)

    with transaction.atomic():
        subscriber = (
            NewsletterSubscriber.objects
            .select_for_update()
            .filter(
                email=normalized,
                status=NewsletterSubscriber.Status.PENDING,
            )
            .first()
        )

        if subscriber is None:
            return None, False

        allowed = cache.add(
            cooldown_key,
            "1",
            timeout=RESEND_COOLDOWN_SECONDS,
        )

        if not allowed:
            return None, False

        subscriber.restart_verification()

        _, created = enqueue_newsletter_email(
            subscriber,
            NewsletterEmailOutbox.Kind.VERIFICATION,
        )

        return subscriber, created


def verify_with_outbox(token):
    """
    Verify the subscription and enqueue the welcome
    message in the same database transaction.

    Invalid or previously used tokens are rejected.
    """
    import uuid

    try:
        token = uuid.UUID(str(token))
    except (ValueError, TypeError, AttributeError):
        raise InvalidNewsletterToken(
            "Invalid verification token."
        )

    with transaction.atomic():
        subscriber = (
            NewsletterSubscriber.objects
            .select_for_update()
            .filter(
                verification_token=token,
            )
            .first()
        )

        if subscriber is None:
            raise InvalidNewsletterToken(
                "Invalid verification token."
            )

        if not subscriber.is_verification_token_valid:
            raise InvalidNewsletterToken(
                "Verification token has expired "
                "or is no longer valid."
            )

        subscriber.activate()

        enqueue_newsletter_email(
            subscriber,
            NewsletterEmailOutbox.Kind.WELCOME,
        )

        return subscriber
