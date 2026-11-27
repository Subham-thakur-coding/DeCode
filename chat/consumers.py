from security.bounded_json import loads_bounded_json
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from django.core.exceptions import ValidationError
from django.db import DatabaseError

from .models import Conversation, Message
from .services import (
    can_access_conversation,
    send_message_with_ack,
)


logger = logging.getLogger(__name__)

SYNC_BATCH_SIZE = 100
MAX_WEBSOCKET_MESSAGE_BYTES = 65536
MAX_DATABASE_ID = 9223372036854775807


class BaseChatConsumer(AsyncJsonWebsocketConsumer):
    conversation_type = None
    group_prefix = None

    async def receive(
        self,
        text_data=None,
        bytes_data=None,
        **kwargs,
    ):
        """Reject invalid payloads before JSON processing."""

        if bytes_data is not None:
            await self.send_error(
                "Binary WebSocket messages are not supported."
            )
            return

        if not isinstance(text_data, str):
            await self.send_error(
                "Invalid JSON message format."
            )
            return

        if len(text_data) > MAX_WEBSOCKET_MESSAGE_BYTES:
            await self.send_error(
                "WebSocket message is too large."
            )
            return

        try:
            encoded_size = len(text_data.encode("utf-8"))

        except UnicodeError:
            await self.send_error(
                "Invalid message encoding."
            )
            return

        if encoded_size > MAX_WEBSOCKET_MESSAGE_BYTES:
            await self.send_error(
                "WebSocket message is too large."
            )
            return

        try:
            content = loads_bounded_json(text_data)

        except (ValueError, UnicodeError, RecursionError):
            logger.warning(
                "Invalid WebSocket JSON received."
            )

            await self.send_error(
                "Invalid JSON message format."
            )
            return

        await self.receive_json(content, **kwargs)

    async def connect(self):
        self.user = self.scope["user"]
        self.joined_group = False

        if (
            not self.user.is_authenticated
            or not self.user.is_active
        ):
            await self.close(code=4401)
            return

        self.conversation_id = self.scope[
            "url_route"
        ]["kwargs"]["conversation_id"]

        self.group_name = (
            f"{self.group_prefix}_{self.conversation_id}"
        )

        if not await self.check_permission():
            await self.close(code=4403)
            return

        # Handle channel-layer outages during connection.
        try:
            await self.channel_layer.group_add(
                self.group_name,
                self.channel_name,
            )

        except (ConnectionError, OSError, TimeoutError):
            logger.exception(
                "Channel-layer failure while joining "
                "chat conversation %s.",
                self.conversation_id,
            )

            await self.close(code=1011)
            return

        self.joined_group = True

        if not await self.check_permission():
            # Recheck authorization after joining the group.
            # A revoked user must never remain connected.
            try:
                await self.channel_layer.group_discard(
                    self.group_name,
                    self.channel_name,
                )

            except (ConnectionError, OSError, TimeoutError):
                logger.exception(
                    "Channel-layer cleanup failed after "
                    "permission revocation for conversation %s.",
                    self.conversation_id,
                )

            finally:
                self.joined_group = False

            await self.close(code=4403)
            return

        await self.accept()

        await self.send_json({
            "type": "connection.ready",
            "conversation_id": self.conversation_id,
        })

    async def disconnect(self, close_code):
        """
        Clean up channel-layer membership.

        A temporary channel-layer outage must not raise
        an unhandled exception during WebSocket shutdown.
        """

        if not getattr(self, "joined_group", False):
            return

        try:
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )

        except (ConnectionError, OSError, TimeoutError):
            logger.exception(
                "Channel-layer cleanup failed while "
                "disconnecting from conversation %s.",
                self.conversation_id,
            )

        finally:
            self.joined_group = False

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            await self.send_error(
                "Invalid message format."
            )
            return

        event_type = content.get("type")

        if event_type not in (
            "message.send",
            "message.sync",
            "message.refresh",
        ):
            await self.send_error(
                "Unsupported event type."
            )
            return

        if not await self.check_permission():
            await self.send_error(
                "You no longer have access to this conversation."
            )
            await self.close(code=4403)
            return

        if event_type == "message.sync":
            await self.handle_message_sync(content)
            return

        if event_type == "message.refresh":
            await self.handle_message_refresh(content)
            return

        await self.handle_message_send(content)

    async def handle_message_send(self, content):
        body = content.get("body")

        if not isinstance(body, str):
            await self.send_error(
                "Message body must be text."
            )
            return

        body = body.strip()

        if not body:
            await self.send_error(
                "Message cannot be empty."
            )
            return

        if len(body) > 5000:
            await self.send_error(
                "Message cannot exceed 5000 characters."
            )
            return

        client_message_id = content.get(
            "client_message_id"
        )

        result = await self.save_message(
            body,
            client_message_id,
        )

        if not result["success"]:
            await self.send_error(result["error"])
            return

        message_data = result["message"]

        # Confirm successful database persistence.
        await self.send_json({
            "type": "message.ack",
            "client_message_id": (
                message_data["client_message_id"]
            ),
            "message": message_data,
            "created": result["created"],
        })

        # A repeated UUID must not generate another broadcast.
        if not result["created"]:
            return

        # Broadcast failures must not invalidate saved messages.
        try:
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "chat.message",
                    "message": message_data,
                },
            )

        except (ConnectionError, OSError, TimeoutError):
            logger.exception(
                "Channel-layer broadcast failed for "
                "conversation %s, message %s. "
                "The message remains saved.",
                self.conversation_id,
                message_data["id"],
            )

            # The sender already received message.ack.
            # Other clients can recover missed messages
            # through message.sync.
            return

    async def handle_message_sync(self, content):
        after_id = content.get("after_id")

        # Reject booleans, floats, strings and negative cursors.
        if (
            type(after_id) is not int
            or after_id < 0
            or after_id > MAX_DATABASE_ID
        ):
            await self.send_error(
                "Synchronization cursor must be a non-negative integer."
            )
            return

        result = await self.fetch_messages_after(
            after_id
        )

        if not result["success"]:
            await self.send_error(result["error"])

            if result.get("access_denied"):
                await self.close(code=4403)

            return

        await self.send_json({
            "type": "message.sync.result",
            "messages": result["messages"],
            "next_after_id": result["next_after_id"],
            "has_more": result["has_more"],
        })

    async def handle_message_refresh(self, content):
        message_ids = content.get("message_ids")

        if (
            not isinstance(message_ids, list)
            or not message_ids
            or len(message_ids) > SYNC_BATCH_SIZE
            or any(
                type(value) is not int
                or value <= 0
                or value > MAX_DATABASE_ID
                for value in message_ids
            )
        ):
            await self.send_error(
                "Provide between 1 and 100 valid message IDs."
            )
            return

        message_ids = sorted(set(message_ids))

        result = await self.fetch_message_refresh(message_ids)

        if not result["success"]:
            await self.send_error(result["error"])

            if result.get("access_denied"):
                await self.close(code=4403)

            return

        await self.send_json({
            "type": "message.refresh.result",
            "messages": result["messages"],
        })


    @database_sync_to_async
    def fetch_message_refresh(self, message_ids):
        try:
            conversation = Conversation.objects.get(
                pk=self.conversation_id,
                conversation_type=self.conversation_type,
            )

            if not can_access_conversation(
                conversation,
                self.user,
            ):
                return {
                    "success": False,
                    "access_denied": True,
                    "error": "Conversation access denied.",
                }

            records = (
                Message.objects
                .filter(
                    conversation=conversation,
                    pk__in=message_ids,
                )
                .select_related("sender", "conversation")
                .order_by("pk")
            )

            records = list(records)
            self.prefetch_active_message_attachments(records)

            return {
                "success": True,
                "messages": [
                    self.serialize_message(message)
                    for message in records
                ],
            }

        except Conversation.DoesNotExist:
            return {
                "success": False,
                "access_denied": True,
                "error": "Conversation not found.",
            }

        except DatabaseError:
            return {
                "success": False,
                "error": "Database temporarily unavailable.",
            }

    async def chat_message(self, event):
        from .realtime import get_message_change_payload

        if not await self.check_permission():
            await self.close(code=4403)
            return

        message_data = event.get("message")

        if not isinstance(message_data, dict):
            return

        message_id = message_data.get("id")

        if type(message_id) is not int:
            return

        payload = await database_sync_to_async(
            get_message_change_payload
        )(
            self.conversation_id,
            self.user,
            message_id,
        )

        if payload is None:
            return

        await self.send_json({
            "type": "message.new",
            "message": payload,
        })


    async def chat_message_changed(self, event):

        from .realtime import (
            ALLOWED_ACTIONS,
            get_message_change_payload,
        )

        action = event.get("action")
        conversation_id = event.get("conversation_id")
        message_id = event.get("message_id")

        if (
            action not in ALLOWED_ACTIONS
            or type(conversation_id) is not int
            or type(message_id) is not int
        ):
            return

        if getattr(self, "group_name", None) not in {
            f"decode_direct_{conversation_id}",
            f"decode_group_{conversation_id}",
        }:
            return

        payload = await database_sync_to_async(
            get_message_change_payload
        )(
            conversation_id,
            self.scope["user"],
            message_id,
        )

        if payload is None:
            return

        await self.send_json({
            "type": "message.changed",
            "action": action,
            "message": payload,
        })

    async def chat_membership_changed(self, event):
        if not await self.check_permission():
            await self.send_json({
                "type": "membership.revoked",
                "message": (
                    "You have been removed from this group."
                ),
            })
            await self.close(code=4403)

    async def send_error(self, message):
        await self.send_json({
            "type": "error",
            "message": message,
        })

    @staticmethod
    def prefetch_active_message_attachments(messages):
        from django.db.models import Prefetch
        from django.db.models import prefetch_related_objects
        from .models import MessageAttachment

        prefetch_related_objects(
            messages,
            Prefetch(
                "attachments",
                queryset=MessageAttachment.objects.filter(
                    deleted_at__isnull=True,
                    reservation__state="STORED",
                ).order_by("pk"),
                to_attr="_decode_active_attachments",
            ),
        )

    @staticmethod
    def serialize_message(message):
        from .api_views import serialize_message

        payload = serialize_message(message)

        payload["sender_name"] = (
            message.sender.full_name
            or message.sender.email
        )

        payload["client_message_id"] = (
            str(message.client_message_id)
            if message.client_message_id
            else None
        )

        payload["conversation_id"] = message.conversation_id
        payload["sender_id"] = message.sender_id
        payload["created_at"] = message.created_at.isoformat()

        return payload

    @database_sync_to_async
    def check_permission(self):
        try:
            conversation = Conversation.objects.get(
                pk=self.conversation_id,
                conversation_type=self.conversation_type,
            )

            return can_access_conversation(
                conversation,
                self.user,
            )

        except (
            Conversation.DoesNotExist,
            DatabaseError,
        ):
            return False

    @database_sync_to_async
    def save_message(self, body, client_message_id):
        try:
            conversation = Conversation.objects.get(
                pk=self.conversation_id,
                conversation_type=self.conversation_type,
            )

            message, created = send_message_with_ack(
                conversation=conversation,
                sender=self.user,
                body=body,
                client_message_id=client_message_id,
            )

            return {
                "success": True,
                "created": created,
                "message": self.serialize_message(message),
            }

        except Conversation.DoesNotExist:
            return {
                "success": False,
                "error": "Conversation not found.",
            }

        except ValidationError as exc:
            return {
                "success": False,
                "error": "; ".join(exc.messages),
            }

        except DatabaseError:
            return {
                "success": False,
                "error": "Database temporarily unavailable.",
            }

    @database_sync_to_async
    def fetch_messages_after(self, after_id):
        try:
            conversation = Conversation.objects.get(
                pk=self.conversation_id,
                conversation_type=self.conversation_type,
            )

            # Recheck authorization inside the database operation.
            if not can_access_conversation(
                conversation,
                self.user,
            ):
                return {
                    "success": False,
                    "access_denied": True,
                    "error": (
                        "You no longer have access "
                        "to this conversation."
                    ),
                }

            queryset = (
                Message.objects
                .filter(
                    conversation=conversation,
                    pk__gt=after_id,
                )
                .select_related("sender")
                .order_by("pk")
            )

            records = list(
                queryset[:SYNC_BATCH_SIZE + 1]
            )

            has_more = len(records) > SYNC_BATCH_SIZE
            page = records[:SYNC_BATCH_SIZE]

            self.prefetch_active_message_attachments(page)

            messages = [
                self.serialize_message(message)
                for message in page
            ]

            next_after_id = (
                page[-1].pk
                if page
                else after_id
            )

            return {
                "success": True,
                "messages": messages,
                "next_after_id": next_after_id,
                "has_more": has_more,
            }

        except Conversation.DoesNotExist:
            return {
                "success": False,
                "access_denied": True,
                "error": "Conversation not found.",
            }

        except DatabaseError:
            return {
                "success": False,
                "error": "Database temporarily unavailable.",
            }


class DirectChatConsumer(BaseChatConsumer):
    conversation_type = Conversation.Type.DIRECT
    group_prefix = "decode_direct"


class GroupChatConsumer(BaseChatConsumer):
    conversation_type = Conversation.Type.GROUP
    group_prefix = "decode_group"
