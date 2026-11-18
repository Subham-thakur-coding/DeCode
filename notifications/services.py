
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Notification


def _validate_user(user):
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
        or not getattr(user, "pk", None)
    ):
        raise ValidationError("An active user is required.")


def create_notification(
    *,
    recipient,
    notification_type,
    title,
    message="",
    target_url="",
    actor=None,
    event_key=None,
):
    """
    Create a notification for an active recipient.

    An event key makes creation idempotent for the
    same recipient and event.
    """
    _validate_user(recipient)

    if actor is not None:
        _validate_user(actor)

    valid_types = {
        choice.value
        for choice in Notification.Type
    }

    if notification_type not in valid_types:
        raise ValidationError("Invalid notification type.")

    if not isinstance(title, str) or not title.strip():
        raise ValidationError("Notification title is required.")

    if not isinstance(message, str):
        raise ValidationError("Notification message must be text.")

    if not isinstance(target_url, str):
        raise ValidationError("Notification URL must be text.")

    if not isinstance(event_key, (str, type(None))):
        raise ValidationError("Invalid notification event key.")

    title = title.strip()
    message = message.strip()
    target_url = target_url.strip()

    if event_key is not None:
        event_key = event_key.strip() or None

    if len(title) > 180:
        raise ValidationError("Notification title is too long.")

    if len(message) > 1000:
        raise ValidationError("Notification message is too long.")

    if len(target_url) > 500:
        raise ValidationError("Notification URL is too long.")

    if event_key is not None and len(event_key) > 200:
        raise ValidationError("Notification event key is too long.")

    # Restrict navigation to internal application paths.
    if target_url and (
        not target_url.startswith("/")
        or target_url.startswith("//")
        or "\\" in target_url
        or any(ord(character) < 32 for character in target_url)
    ):
        raise ValidationError(
            "Notification URL must be an internal path."
        )

    values = {
        "actor": actor,
        "notification_type": notification_type,
        "title": title,
        "message": message,
        "target_url": target_url,
    }

    if event_key is None:
        return Notification.objects.create(
            recipient=recipient,
            **values,
        ), True

    # Database uniqueness prevents duplicates even when
    # multiple requests race to create the same event.
    with transaction.atomic():
        notification, created = (
            Notification.objects.get_or_create(
                recipient=recipient,
                event_key=event_key,
                defaults=values,
            )
        )

    return notification, created


def get_user_notifications(user):
    """Return notifications belonging only to this user."""
    _validate_user(user)

    return (
        Notification.objects
        .filter(recipient=user)
        .select_related("actor")
        .order_by("-created_at", "-pk")
    )


def get_unread_count(user):
    _validate_user(user)

    return Notification.objects.filter(
        recipient=user,
        is_read=False,
    ).count()


def mark_notification_read(*, user, notification_id):
    """
    Mark only the requesting user's notification as read.

    Returns True when updated, False when already read
    or when no matching notification exists.
    """
    _validate_user(user)

    if type(notification_id) is not int or notification_id <= 0:
        raise ValidationError("Invalid notification ID.")

    return bool(
        Notification.objects.filter(
            pk=notification_id,
            recipient=user,
            is_read=False,
        ).update(
            is_read=True,
            read_at=timezone.now(),
        )
    )


def mark_all_notifications_read(*, user):
    """Mark this user's unread notifications as read."""
    _validate_user(user)

    return Notification.objects.filter(
        recipient=user,
        is_read=False,
    ).update(
        is_read=True,
        read_at=timezone.now(),
    )
