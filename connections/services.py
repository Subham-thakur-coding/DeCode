
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from moderation.models import AccountRestriction
from moderation.restriction_services import require_feature_access
from notifications.models import Notification
from notifications.services import create_notification

from .models import Connection


def require_connection_write_access(user):
    """
    Block connection mutations for accounts with an active
    PLATFORM restriction.

    Other restriction categories do not affect Connections.
    """
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
    ):
        raise ValidationError("An active account is required.")

    require_feature_access(
        user,
        AccountRestriction.RestrictionType.PLATFORM,
    )


def _developer_name(user):
    """
    Return a display name compatible with DeCode's
    custom User model.
    """
    name = getattr(user, "full_name", "") or ""

    if isinstance(name, str):
        name = name.strip()
    else:
        name = ""

    return name or user.email


def _schedule_connection_notification(
    *,
    recipient,
    actor,
    notification_type,
    title,
    message,
    event_key,
):
    """
    Create a notification only after the database
    transaction commits successfully.
    """

    def create_after_commit():
        create_notification(
            recipient=recipient,
            actor=actor,
            notification_type=notification_type,
            title=title,
            message=message,
            target_url="/connections/",
            event_key=event_key,
        )

    transaction.on_commit(create_after_commit)


def get_connection(user_a, user_b):
    if user_a.pk == user_b.pk:
        return None

    low, high = sorted([user_a.pk, user_b.pk])

    return Connection.objects.filter(
        user_low_id=low,
        user_high_id=high,
    ).first()


def send_connection_request(sender, receiver):
    require_connection_write_access(sender)

    if sender.pk == receiver.pk:
        raise ValidationError("You cannot connect with yourself.")

    if not sender.is_active or not receiver.is_active:
        raise ValidationError("Both accounts must be active.")

    low, high = sorted([sender.pk, receiver.pk])

    try:
        with transaction.atomic():
            connection, created = Connection.objects.get_or_create(
                user_low_id=low,
                user_high_id=high,
                defaults={
                    "sender": sender,
                    "receiver": receiver,
                    "status": Connection.Status.PENDING,
                },
            )

            if created:
                _schedule_connection_notification(
                    recipient=receiver,
                    actor=sender,
                    notification_type=Notification.Type.CONNECTION_REQUEST,
                    title="New connection request",
                    message=(
                        f"{_developer_name(sender)} "
                        "wants to connect with you."
                    ),
                    event_key=f"connection:{connection.pk}:request:initial",
                )

                return connection, "sent"

            connection = Connection.objects.select_for_update().get(
                pk=connection.pk
            )

            if connection.status == Connection.Status.ACCEPTED:
                raise ValidationError("You are already connected.")

            if connection.status == Connection.Status.PENDING:
                if connection.sender_id == sender.pk:
                    raise ValidationError(
                        "You have already sent a connection request."
                    )

                raise ValidationError(
                    "This developer has already sent you a request. "
                    "Accept it from your incoming requests."
                )

            connection.sender = sender
            connection.receiver = receiver
            connection.status = Connection.Status.PENDING
            connection.save(
                update_fields=[
                    "sender",
                    "receiver",
                    "status",
                    "updated_at",
                ]
            )

            _schedule_connection_notification(
                recipient=receiver,
                actor=sender,
                notification_type=Notification.Type.CONNECTION_REQUEST,
                title="New connection request",
                message=(
                    f"{_developer_name(sender)} "
                    "wants to connect with you."
                ),
                event_key=(
                    f"connection:{connection.pk}:request:"
                    f"{connection.updated_at.isoformat()}"
                ),
            )

            return connection, "sent"

    except IntegrityError:
        raise ValidationError(
            "A connection request already exists. Please refresh."
        )


def accept_connection_request(connection, user):
    require_connection_write_access(user)

    with transaction.atomic():
        connection = Connection.objects.select_for_update().get(
            pk=connection.pk
        )

        if connection.receiver_id != user.pk:
            raise ValidationError(
                "Only the recipient can accept this request."
            )

        if connection.status != Connection.Status.PENDING:
            raise ValidationError("This request is no longer pending.")

        connection.status = Connection.Status.ACCEPTED
        connection.save(update_fields=["status", "updated_at"])

        _schedule_connection_notification(
            recipient=connection.sender,
            actor=user,
            notification_type=Notification.Type.CONNECTION_ACCEPTED,
            title="Connection request accepted",
            message=(
                f"{_developer_name(user)} "
                "accepted your connection request."
            ),
            event_key=(
                f"connection:{connection.pk}:accepted:"
                f"{connection.updated_at.isoformat()}"
            ),
        )

        return connection


def reject_connection_request(connection, user):
    require_connection_write_access(user)

    with transaction.atomic():
        connection = Connection.objects.select_for_update().get(
            pk=connection.pk
        )

        if connection.receiver_id != user.pk:
            raise ValidationError(
                "Only the recipient can reject this request."
            )

        if connection.status != Connection.Status.PENDING:
            raise ValidationError("This request is no longer pending.")

        connection.status = Connection.Status.REJECTED
        connection.save(update_fields=["status", "updated_at"])

        return connection


def cancel_connection_request(connection, user):
    require_connection_write_access(user)

    with transaction.atomic():
        connection = Connection.objects.select_for_update().get(
            pk=connection.pk
        )

        if connection.sender_id != user.pk:
            raise ValidationError(
                "Only the sender can cancel this request."
            )

        if connection.status != Connection.Status.PENDING:
            raise ValidationError("This request is no longer pending.")

        connection.delete()


def remove_connection(connection, user):
    require_connection_write_access(user)

    with transaction.atomic():
        connection = Connection.objects.select_for_update().get(
            pk=connection.pk
        )

        if user.pk not in [
            connection.sender_id,
            connection.receiver_id,
        ]:
            raise ValidationError(
                "You cannot remove another user's connection."
            )

        if connection.status != Connection.Status.ACCEPTED:
            raise ValidationError("This connection is not accepted.")

        connection.delete()


def are_connected(user_a, user_b):
    connection = get_connection(user_a, user_b)

    return bool(
        connection
        and connection.status == Connection.Status.ACCEPTED
    )
