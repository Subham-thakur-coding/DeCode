
import hashlib
import logging
import uuid

from django.core.cache import cache
from django.db import transaction

from .models import NewsletterSubscriber


logger = logging.getLogger(__name__)

RESEND_COOLDOWN_SECONDS = 300


class NewsletterServiceError(Exception):
    """Base exception for newsletter service failures."""


class InvalidNewsletterToken(NewsletterServiceError):
    """Raised when a token is invalid, expired, or already used."""


def normalize_subscriber_email(email):
    """
    Normalize and validate an email address.
    """
    email = NewsletterSubscriber.normalize_email(email)

    subscriber = NewsletterSubscriber(email=email)

    subscriber.full_clean(
        exclude=[
            "id",
            "status",
            "verification_token",
            "verification_token_created_at",
            "unsubscribe_token",
            "created_at",
            "updated_at",
            "verified_at",
            "unsubscribed_at",
        ],
        validate_unique=False,
        validate_constraints=False,
    )

    return subscriber.email


def _resend_cooldown_key(normalized_email):
    identifier = hashlib.sha256(
        normalized_email.encode("utf-8")
    ).hexdigest()

    return f"newsletter:verification-resend:{identifier}"


def register_subscription(email):
    """
    Register a subscriber.

    Existing PENDING, ACTIVE and UNSUBSCRIBED
    subscriptions are not changed.

    Returns:
        (subscriber, should_send_verification)
    """
    normalized_email = normalize_subscriber_email(email)

    with transaction.atomic():
        subscriber, created = (
            NewsletterSubscriber.objects.get_or_create(
                email=normalized_email,
            )
        )

        return subscriber, created


def prepare_verification_resend(email):
    """
    Prepare a resend for an existing pending subscriber.

    This remains available for compatibility with
    existing service tests and callers.

    For HTTP email delivery, prefer
    resend_verification_with_delivery(), which ensures
    database changes roll back if sending fails.

    Returns:
        (subscriber, should_send)
    """
    normalized_email = normalize_subscriber_email(email)

    subscriber = NewsletterSubscriber.objects.filter(
        email=normalized_email,
        status=NewsletterSubscriber.Status.PENDING,
    ).first()

    if subscriber is None:
        return None, False

    cooldown_key = _resend_cooldown_key(
        normalized_email
    )

    allowed = cache.add(
        cooldown_key,
        "1",
        timeout=RESEND_COOLDOWN_SECONDS,
    )

    if not allowed:
        return None, False

    try:
        with transaction.atomic():
            subscriber = (
                NewsletterSubscriber.objects
                .select_for_update()
                .filter(
                    pk=subscriber.pk,
                    status=NewsletterSubscriber.Status.PENDING,
                )
                .first()
            )

            if subscriber is None:
                return None, False

            subscriber.restart_verification()

            return subscriber, True

    except Exception:
        # Keep the cooldown rather than risk deleting a
        # newer request's throttle entry.
        logger.exception(
            "Newsletter resend preparation failed."
        )
        raise


def resend_verification_with_delivery(
    email,
    send_callback,
):
    """
    Rotate a pending subscriber's verification token
    and send the replacement email as one coordinated
    operation.

    The callback receives the updated subscriber.

    If sending raises an exception, the database
    transaction rolls back. The previous token and
    verification timestamp remain unchanged.

    The cooldown remains in place after a failure
    to limit repeated email attempts.

    Returns:
        (subscriber, sent)

    Unknown, active, unsubscribed or rate-limited:
        (None, False)

    Eligible pending subscriber:
        (subscriber, True)

    Important:
    The email is sent while holding a database lock.
    This prevents a competing verification or resend
    from changing the subscription during delivery.

    Email delivery is not transactional: a mail server
    may accept a message before reporting a later
    failure. Therefore, this protects database state
    against reported failures, but cannot guarantee
    exactly-once email delivery.
    """
    if not callable(send_callback):
        raise TypeError(
            "send_callback must be callable."
        )

    normalized_email = normalize_subscriber_email(
        email
    )

    with transaction.atomic():
        subscriber = (
            NewsletterSubscriber.objects
            .select_for_update()
            .filter(
                email=normalized_email,
                status=NewsletterSubscriber.Status.PENDING,
            )
            .first()
        )

        if subscriber is None:
            return None, False

        cooldown_key = _resend_cooldown_key(
            normalized_email
        )

        allowed = cache.add(
            cooldown_key,
            "1",
            timeout=RESEND_COOLDOWN_SECONDS,
        )

        if not allowed:
            return None, False

        subscriber.restart_verification()

        # If this callback raises, transaction.atomic()
        # restores the previous database token.
        send_callback(subscriber)

        return subscriber, True


def verify_subscription(token):
    """
    Verify a pending newsletter subscription.

    Only the current unexpired verification token
    can activate the subscriber.
    """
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
            .filter(verification_token=token)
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

        return subscriber


def unsubscribe_subscription(token):
    """
    Unsubscribe an active subscriber using their
    current unsubscribe token.

    The HTTP layer must require POST confirmation.
    """
    try:
        token = uuid.UUID(str(token))

    except (ValueError, TypeError, AttributeError):
        raise InvalidNewsletterToken(
            "Invalid unsubscribe token."
        )

    with transaction.atomic():
        subscriber = (
            NewsletterSubscriber.objects
            .select_for_update()
            .filter(unsubscribe_token=token)
            .first()
        )

        if subscriber is None:
            raise InvalidNewsletterToken(
                "Invalid unsubscribe token."
            )

        if subscriber.status != NewsletterSubscriber.Status.ACTIVE:
            raise InvalidNewsletterToken(
                "Subscription is not active."
            )

        subscriber.unsubscribe()

        return subscriber
