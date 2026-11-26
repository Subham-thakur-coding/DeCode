from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from media_security.quotas import mark_cleanup_required

from .models import Conversation, Message, MessageAttachment
from .services import (
    can_access_conversation,
    require_chat_write_access,
    send_message_with_ack,
    normalize_client_message_id,
)


def require_conversation_access(conversation, user):

    if not can_access_conversation(
        conversation,
        user,
    ):
        raise ValidationError(
            "You do not have access to this conversation."
        )


def lock_conversation(conversation):

    return Conversation.objects.select_for_update().get(
        pk=conversation.pk,
    )


def normalize_body(body):

    if not isinstance(body, str):
        raise ValidationError(
            "Message body must be text."
        )

    body = body.strip()

    if not body:
        raise ValidationError(
            "A message cannot be empty."
        )

    if len(body) > 5000:
        raise ValidationError(
            "Messages cannot exceed 5000 characters."
        )

    return body


def get_reply_target(conversation, message_id):

    if type(message_id) is not int or message_id <= 0:
        raise ValidationError(
            "Invalid reply message."
        )

    message = Message.objects.filter(
        pk=message_id,
        conversation=conversation,
        deleted_at__isnull=True,
    ).first()

    if message is None:
        raise ValidationError(
            "Reply message is unavailable."
        )

    return message


def get_owned_message(conversation, sender, message_id):

    if type(message_id) is not int or message_id <= 0:
        raise ValidationError(
            "Invalid message."
        )

    message = (
        Message.objects.select_for_update()
        .filter(
            pk=message_id,
            conversation=conversation,
            sender=sender,
        )
        .first()
    )

    if message is None:
        raise ValidationError(
            "You cannot modify this message."
        )

    return message


@transaction.atomic
def reply_to_message(
    conversation,
    sender,
    message_id,
    body,
    client_message_id=None,
):

    body = normalize_body(body)

    if type(message_id) is not int or message_id <= 0:
        raise ValidationError(
            "Invalid reply message."
        )

    client_message_id = normalize_client_message_id(
        client_message_id
    )

    conversation = lock_conversation(conversation)

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    if client_message_id is not None:

        existing = Message.objects.filter(
            conversation=conversation,
            sender=sender,
            client_message_id=client_message_id,
        ).first()

        if existing is not None:

            if (
                existing.deleted_at is not None
                or existing.edited_at is not None
                or existing.has_attachment
                or existing.body != body
                or existing.reply_to_id != message_id
            ):
                raise ValidationError(
                    "This message ID was already used."
                )

            return existing, False

    target = get_reply_target(
        conversation,
        message_id,
    )

    message, created = send_message_with_ack(
        conversation=conversation,
        sender=sender,
        body=body,
        client_message_id=client_message_id,
    )

    if not created:
        raise ValidationError(
            "This message ID was already used."
        )

    message.reply_to = target

    message.save(
        update_fields=["reply_to"],
    )

    return message, True


@transaction.atomic
def edit_message(
    conversation,
    sender,
    message_id,
    body,
):

    body = normalize_body(body)

    conversation = lock_conversation(conversation)

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    message = get_owned_message(
        conversation,
        sender,
        message_id,
    )

    if message.deleted_at is not None:
        raise ValidationError(
            "Deleted messages cannot be edited."
        )

    if message.body == body:
        return message, False

    message.body = body
    message.edited_at = timezone.now()

    message.save(
        update_fields=[
            "body",
            "edited_at",
        ],
    )

    return message, True


@transaction.atomic
def delete_message_for_everyone(
    conversation,
    sender,
    message_id,
):

    conversation = lock_conversation(conversation)

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    message = get_owned_message(
        conversation,
        sender,
        message_id,
    )

    if message.deleted_at is not None:
        return message, False

    now = timezone.now()

    attachments = list(
        MessageAttachment.objects
        .select_for_update()
        .filter(
            message=message,
            deleted_at__isnull=True,
        )
        .order_by("pk")
    )

    for attachment in attachments:

        mark_cleanup_required(
            attachment.reservation_id
        )

        attachment.deleted_at = now

        attachment.save(
            update_fields=["deleted_at"],
        )

    message.body = ""
    message.has_attachment = False
    message.reply_to = None
    message.deleted_at = now

    message.save(
        update_fields=[
            "body",
            "has_attachment",
            "reply_to",
            "deleted_at",
        ],
    )

    return message, True
