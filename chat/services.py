
import logging
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.urls import reverse

from notifications.models import Notification
from notifications.services import create_notification

from connections.models import Connection

from moderation.models import AccountRestriction
from moderation.restriction_services import require_feature_access

from .models import (
    Conversation,
    ConversationMember,
    Message,
)


User = get_user_model()
logger = logging.getLogger(__name__)


def _schedule_chat_notification(
    *,
    recipient_id,
    actor_id,
    notification_type,
    title,
    message,
    target_url,
    event_key,
):
    """Notify after commit, not for a rolled-back chat operation."""

    def notify():
        recipient = User.objects.filter(
            pk=recipient_id,
            is_active=True,
        ).first()

        actor = User.objects.filter(
            pk=actor_id,
            is_active=True,
        ).first()

        if recipient is None or actor is None:
            return

        create_notification(
            recipient=recipient,
            actor=actor,
            notification_type=notification_type,
            title=title,
            message=message,
            target_url=target_url,
            event_key=event_key,
        )

    def notify_safely():
        try:
            notify()

        except Exception as exc:
            logger.warning(
                "Chat notification failed: %s",
                type(exc).__name__,
            )

    transaction.on_commit(notify_safely)


def _developer_name(user):
    return (
        getattr(user, "full_name", "")
        or user.email
    ).strip()


def require_active_user(user):
    if (
        not user
        or not user.is_authenticated
        or not user.pk
        or not User.objects.filter(
            pk=user.pk,
            is_active=True,
        ).exists()
    ):
        raise ValidationError(
            "An active account is required."
        )


def require_chat_write_access(user):
    """
    Require an active account with permission to perform
    chat write operations.

    PLATFORM and CHAT restrictions block these operations.
    """
    require_active_user(user)

    require_feature_access(
        user,
        AccountRestriction.RestrictionType.CHAT,
    )


def require_accepted_connection(user_a, user_b):
    require_active_user(user_a)
    require_active_user(user_b)

    if user_a.pk == user_b.pk:
        raise ValidationError(
            "You cannot message yourself."
        )

    low, high = sorted([user_a.pk, user_b.pk])

    if not Connection.objects.filter(
        user_low_id=low,
        user_high_id=high,
        status=Connection.Status.ACCEPTED,
    ).exists():
        raise ValidationError(
            "An accepted developer connection is required."
        )


def get_or_create_direct_conversation(user_a, user_b):
    require_chat_write_access(user_a)
    require_accepted_connection(user_a, user_b)

    low, high = sorted([user_a.pk, user_b.pk])

    try:
        with transaction.atomic():
            require_chat_write_access(user_a)

            conversation, created = (
                Conversation.objects.get_or_create(
                    conversation_type=Conversation.Type.DIRECT,
                    user_low_id=low,
                    user_high_id=high,
                    defaults={"created_by": user_a},
                )
            )

            require_accepted_connection(user_a, user_b)

            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user_id=low,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )

            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user_id=high,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )

            return conversation, created

    except IntegrityError as exc:
        raise ValidationError(
            "Could not create the conversation. Please retry."
        ) from exc


def create_group_conversation(
    creator,
    title,
    invited_users=None,
):
    require_chat_write_access(creator)

    title = (title or "").strip()

    if not title:
        raise ValidationError(
            "A group name is required."
        )

    if len(title) > 120:
        raise ValidationError(
            "Group names cannot exceed 120 characters."
        )

    invited_users = list(invited_users or [])
    unique_users = {}

    for user in invited_users:
        require_active_user(user)

        if user.pk == creator.pk:
            continue

        require_accepted_connection(creator, user)
        unique_users[user.pk] = user

    with transaction.atomic():
        require_chat_write_access(creator)

        conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title=title,
            created_by=creator,
        )

        ConversationMember.objects.create(
            conversation=conversation,
            user=creator,
            role=ConversationMember.Role.OWNER,
        )

        for user in unique_users.values():
            membership = ConversationMember.objects.create(
                conversation=conversation,
                user=user,
                role=ConversationMember.Role.MEMBER,
            )

            _schedule_chat_notification(
                recipient_id=user.pk,
                actor_id=creator.pk,
                notification_type=(
                    Notification.Type.GROUP_INVITATION
                ),
                title="Added to a group conversation",
                message=(
                    f"{_developer_name(creator)} "
                    f"added you to {conversation.title}."
                ),
                target_url=reverse(
                    "chat:group_detail",
                    kwargs={
                        "conversation_id": conversation.pk,
                    },
                ),
                event_key=(
                    f"chat:group:member:"
                    f"{membership.pk}:invited"
                ),
            )

        return conversation


def require_group_owner(conversation, user):
    require_active_user(user)

    if conversation.conversation_type != Conversation.Type.GROUP:
        raise ValidationError(
            "This is not a group conversation."
        )

    if not ConversationMember.objects.filter(
        conversation=conversation,
        user=user,
        role=ConversationMember.Role.OWNER,
    ).exists():
        raise ValidationError(
            "Only the group owner can manage members."
        )


def add_group_member(conversation, owner, new_member):
    require_chat_write_access(owner)
    require_group_owner(conversation, owner)

    with transaction.atomic():
        conversation = (
            Conversation.objects.select_for_update().get(
                pk=conversation.pk,
            )
        )

        require_chat_write_access(owner)
        require_group_owner(conversation, owner)
        require_accepted_connection(owner, new_member)

        membership, created = (
            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user=new_member,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )
        )

        if created:
            _schedule_chat_notification(
                recipient_id=new_member.pk,
                actor_id=owner.pk,
                notification_type=(
                    Notification.Type.GROUP_INVITATION
                ),
                title="Added to a group conversation",
                message=(
                    f"{_developer_name(owner)} "
                    f"added you to {conversation.title}."
                ),
                target_url=reverse(
                    "chat:group_detail",
                    kwargs={
                        "conversation_id": conversation.pk,
                    },
                ),
                event_key=(
                    f"chat:group:member:"
                    f"{membership.pk}:invited"
                ),
            )

        return membership, created


def remove_group_member(conversation, owner, member):
    require_chat_write_access(owner)
    require_group_owner(conversation, owner)

    if owner.pk == member.pk:
        raise ValidationError(
            "The group owner cannot remove themselves."
        )

    with transaction.atomic():
        conversation = (
            Conversation.objects.select_for_update().get(
                pk=conversation.pk,
            )
        )

        require_chat_write_access(owner)
        require_group_owner(conversation, owner)

        deleted_count, _ = (
            ConversationMember.objects.filter(
                conversation=conversation,
                user=member,
                role=ConversationMember.Role.MEMBER,
            ).delete()
        )

        return deleted_count > 0


def can_access_conversation(conversation, user):
    """
    Preserve existing read access and membership rules.

    CHAT restrictions block writing, not viewing history.
    """
    if (
        not user
        or not user.is_authenticated
        or not user.pk
        or not user.is_active
    ):
        return False

    if not User.objects.filter(
        pk=user.pk,
        is_active=True,
    ).exists():
        return False

    if not ConversationMember.objects.filter(
        conversation=conversation,
        user_id=user.pk,
    ).exists():
        return False

    if conversation.conversation_type == Conversation.Type.GROUP:
        return True

    if conversation.conversation_type != Conversation.Type.DIRECT:
        return False

    if user.pk not in (
        conversation.user_low_id,
        conversation.user_high_id,
    ):
        return False

    return Connection.objects.filter(
        user_low_id=conversation.user_low_id,
        user_high_id=conversation.user_high_id,
        status=Connection.Status.ACCEPTED,
        user_low__is_active=True,
        user_high__is_active=True,
    ).exists()


def normalize_client_message_id(client_message_id):
    if client_message_id is None:
        return None

    if isinstance(client_message_id, uuid.UUID):
        return client_message_id

    if not isinstance(client_message_id, str):
        raise ValidationError(
            "Client message ID must be a valid UUID."
        )

    try:
        return uuid.UUID(client_message_id)
    except (ValueError, AttributeError) as exc:
        raise ValidationError(
            "Client message ID must be a valid UUID."
        ) from exc


def send_message_with_ack(
    conversation,
    sender,
    body,
    client_message_id,
):
    body = (body or "").strip()

    if not body:
        raise ValidationError(
            "A message cannot be empty."
        )

    if len(body) > 5000:
        raise ValidationError(
            "Messages cannot exceed 5000 characters."
        )

    client_message_id = normalize_client_message_id(
        client_message_id
    )

    with transaction.atomic():
        conversation = (
            Conversation.objects.select_for_update().get(
                pk=conversation.pk,
            )
        )

        if not can_access_conversation(
            conversation,
            sender,
        ):
            raise ValidationError(
                "You do not have permission "
                "to send messages here."
            )

        # Enforce before checking existing message IDs.
        # A restricted user must not receive a successful
        # acknowledgment for a message retry.
        require_chat_write_access(sender)

        if client_message_id is not None:
            existing = Message.objects.filter(
                conversation=conversation,
                sender=sender,
                client_message_id=client_message_id,
            ).first()

            if existing is not None:
                if (
                    existing.body != body
                    or existing.has_attachment
                    or existing.reply_to_id is not None
                    or existing.deleted_at is not None
                    or existing.edited_at is not None
                ):
                    raise ValidationError(
                        "This message ID was already used "
                        "for different content."
                    )

                return existing, False

        message = Message.objects.create(
            conversation=conversation,
            sender=sender,
            body=body,
            client_message_id=client_message_id,
        )

        Conversation.objects.filter(
            pk=conversation.pk,
        ).update(
            updated_at=timezone.now(),
        )

        if conversation.conversation_type == Conversation.Type.DIRECT:
            recipient_id = (
                conversation.user_high_id
                if sender.pk == conversation.user_low_id
                else conversation.user_low_id
            )

            _schedule_chat_notification(
                recipient_id=recipient_id,
                actor_id=sender.pk,
                notification_type=(
                    Notification.Type.DIRECT_MESSAGE
                ),
                title="New direct message",
                message=(
                    f"{_developer_name(sender)} "
                    "sent you a message."
                ),
                target_url=reverse(
                    "chat:direct",
                    kwargs={
                        "conversation_id": conversation.pk,
                    },
                ),
                event_key=(
                    f"chat:direct:message:{message.pk}"
                ),
            )

        return message, True


def send_message(conversation, sender, body):
    """
    Preserve the original service API for existing callers.
    """
    message, _ = send_message_with_ack(
        conversation=conversation,
        sender=sender,
        body=body,
        client_message_id=None,
    )

    return message


def schedule_attachment_notification(message):
    conversation = message.conversation

    if (
        conversation.conversation_type
        != Conversation.Type.DIRECT
        or not message.has_attachment
        or message.deleted_at is not None
    ):
        return

    recipient_id = (
        conversation.user_high_id
        if message.sender_id == conversation.user_low_id
        else conversation.user_low_id
    )

    _schedule_chat_notification(
        recipient_id=recipient_id,
        actor_id=message.sender_id,
        notification_type=Notification.Type.DIRECT_MESSAGE,
        title="New direct message",
        message=(
            f"{_developer_name(message.sender)} "
            "sent you an attachment."
        ),
        target_url=reverse(
            "chat:direct",
            kwargs={
                "conversation_id": conversation.pk,
            },
        ),
        event_key=(
            f"chat:direct:message:{message.pk}"
        ),
    )
