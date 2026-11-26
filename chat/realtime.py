import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from .models import Conversation, Message
from .services import (
    can_access_conversation,
    schedule_attachment_notification,
)


logger = logging.getLogger(__name__)


ALLOWED_ACTIONS = frozenset({
    "created",
    "edited",
    "deleted",
})


def conversation_group_name(conversation):

    if conversation.conversation_type == Conversation.Type.DIRECT:
        return f"decode_direct_{conversation.pk}"

    if conversation.conversation_type == Conversation.Type.GROUP:
        return f"decode_group_{conversation.pk}"

    raise ValueError("Unsupported conversation type.")


def publish_message_change(message, action):

    if action not in ALLOWED_ACTIONS:
        raise ValueError("Unsupported message action.")

    group_name = conversation_group_name(
        message.conversation
    )

    event = {
        "type": "chat.message_changed",
        "conversation_id": message.conversation_id,
        "message_id": message.pk,
        "action": action,
    }

    def publish():

        try:

            layer = get_channel_layer()

            if layer is None:

                logger.warning(
                    "Chat channel layer is unavailable."
                )

                return

            async_to_sync(layer.group_send)(
                group_name,
                event,
            )

        except Exception as exc:

            logger.warning(
                "Chat change broadcast failed: %s",
                type(exc).__name__,
            )

    if action == "created" and message.has_attachment:
        try:
            schedule_attachment_notification(message)

        except Exception as exc:
            logger.warning(
                "Attachment notification scheduling failed: %s",
                type(exc).__name__,
            )

    transaction.on_commit(publish)


def get_message_change_payload(
    conversation_id,
    user,
    message_id,
):

    from .api_views import serialize_message

    conversation = Conversation.objects.filter(
        pk=conversation_id,
    ).first()

    if conversation is None:
        return None

    if not can_access_conversation(
        conversation,
        user,
    ):
        return None

    message = (
        Message.objects
        .select_related("sender", "conversation")
        .filter(
            pk=message_id,
            conversation_id=conversation_id,
        )
        .first()
    )

    if message is None:
        return None

    payload = serialize_message(message)

    payload["sender_name"] = (
        message.sender.full_name
        or message.sender.email
    )

    payload["conversation_id"] = message.conversation_id
    payload["sender_id"] = message.sender_id
    payload["created_at"] = message.created_at.isoformat()
    payload["client_message_id"] = (
        str(message.client_message_id)
        if message.client_message_id
        else None
    )

    return payload
