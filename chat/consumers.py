
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from django.core.exceptions import ValidationError
from django.db import DatabaseError

from .models import Conversation
from .services import (
    can_access_conversation,
    send_message,
)


class BaseChatConsumer(AsyncJsonWebsocketConsumer):
    conversation_type = None
    group_prefix = None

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

        await self.channel_layer.group_add(
            self.group_name,
            self.channel_name,
        )
        self.joined_group = True

        if not await self.check_permission():
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )
            self.joined_group = False
            await self.close(code=4403)
            return

        await self.accept()

        await self.send_json({
            "type": "connection.ready",
            "conversation_id": self.conversation_id,
        })

    async def disconnect(self, close_code):
        if getattr(self, "joined_group", False):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )
            self.joined_group = False

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            await self.send_error("Invalid message format.")
            return

        if content.get("type") != "message.send":
            await self.send_error("Unsupported event type.")
            return

        if not await self.check_permission():
            await self.send_error(
                "You no longer have access to this conversation."
            )
            await self.close(code=4403)
            return

        body = content.get("body")

        if not isinstance(body, str):
            await self.send_error("Message body must be text.")
            return

        body = body.strip()

        if not body:
            await self.send_error("Message cannot be empty.")
            return

        if len(body) > 5000:
            await self.send_error(
                "Message cannot exceed 5000 characters."
            )
            return

        result = await self.save_message(body)

        if not result["success"]:
            await self.send_error(result["error"])
            return

        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "chat.message",
                "message": result["message"],
            },
        )

    async def chat_message(self, event):
        # Recheck membership before every delivery.
        if not await self.check_permission():
            await self.close(code=4403)
            return

        await self.send_json({
            "type": "message.new",
            "message": event["message"],
        })

    async def chat_membership_changed(self, event):
        # The event is broadcast to the whole group,
        # but only users whose access was revoked close.
        if not await self.check_permission():
            await self.send_json({
                "type": "membership.revoked",
                "message": "You have been removed from this group.",
            })
            await self.close(code=4403)

    async def send_error(self, message):
        await self.send_json({
            "type": "error",
            "message": message,
        })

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
    def save_message(self, body):
        try:
            conversation = Conversation.objects.get(
                pk=self.conversation_id,
                conversation_type=self.conversation_type,
            )

            message = send_message(
                conversation=conversation,
                sender=self.user,
                body=body,
            )

            sender_name = (
                message.sender.full_name
                or message.sender.email
            )

            return {
                "success": True,
                "message": {
                    "id": message.pk,
                    "conversation_id": conversation.pk,
                    "sender_id": message.sender_id,
                    "sender_name": sender_name,
                    "body": message.body,
                    "created_at": message.created_at.isoformat(),
                },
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


class DirectChatConsumer(BaseChatConsumer):
    conversation_type = Conversation.Type.DIRECT
    group_prefix = "decode_direct"


class GroupChatConsumer(BaseChatConsumer):
    conversation_type = Conversation.Type.GROUP
    group_prefix = "decode_group"
