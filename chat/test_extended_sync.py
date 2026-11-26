import uuid

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TransactionTestCase, override_settings

from connections.models import Connection
from notifications.models import Notification

from .models import Message
from .routing import websocket_urlpatterns
from .services import (
    get_or_create_direct_conversation,
    create_group_conversation,
    remove_group_member,
    send_message_with_ack,
    schedule_attachment_notification,
)
from .message_actions import (
    edit_message,
    delete_message_for_everyone,
    reply_to_message,
)
from .realtime import publish_message_change


User = get_user_model()


@override_settings(
    CHANNEL_LAYERS={
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        },
    },
)
class ExtendedSyncTests(TransactionTestCase):

    def setUp(self):
        self.alice = User.objects.create_user(
            email="extended-alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )

        self.bob = User.objects.create_user(
            email="extended-bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )

        Connection.objects.create(
            sender=self.alice,
            receiver=self.bob,
            status=Connection.Status.ACCEPTED,
        )

        self.direct, _ = get_or_create_direct_conversation(
            self.alice,
            self.bob,
        )

        self.group = create_group_conversation(
            creator=self.alice,
            title="Extended synchronization",
            invited_users=[self.bob],
        )

        self.message = Message.objects.create(
            conversation=self.direct,
            sender=self.alice,
            body="Original message",
        )

    async def connect_socket(self, group=False):
        if group:
            path = f"/ws/chat/groups/{self.group.pk}/"
        else:
            path = f"/ws/chat/direct/{self.direct.pk}/"

        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            path,
        )

        socket.scope["user"] = self.bob

        connected, _ = await socket.connect()
        self.assertTrue(connected)

        ready = await socket.receive_json_from(timeout=3)
        self.assertEqual(ready["type"], "connection.ready")

        return socket

    async def refresh(self, socket, ids):
        await socket.send_json_to({
            "type": "message.refresh",
            "message_ids": ids,
        })

        return await socket.receive_json_from(timeout=5)

    def test_refresh_recovers_edited_message(self):
        edit_message(
            self.direct,
            self.alice,
            self.message.pk,
            "Edited while offline",
        )

        async_to_sync(self.check_edited_refresh)()

    async def check_edited_refresh(self):
        socket = await self.connect_socket()

        try:
            result = await self.refresh(
                socket,
                [self.message.pk],
            )

            self.assertEqual(
                result["type"],
                "message.refresh.result",
            )

            self.assertEqual(
                result["messages"][0]["body"],
                "Edited while offline",
            )
        finally:
            await socket.disconnect()

    def test_refresh_recovers_deleted_message(self):
        delete_message_for_everyone(
            self.direct,
            self.alice,
            self.message.pk,
        )

        async_to_sync(self.check_deleted_refresh)()

    async def check_deleted_refresh(self):
        socket = await self.connect_socket()

        try:
            result = await self.refresh(
                socket,
                [self.message.pk],
            )

            self.assertEqual(
                result["type"],
                "message.refresh.result",
            )

            self.assertFalse(
                result["messages"][0]["body"]
            )
        finally:
            await socket.disconnect()

    def test_refresh_deduplicates_ids(self):
        async_to_sync(self.check_duplicate_refresh)()

    async def check_duplicate_refresh(self):
        socket = await self.connect_socket()

        try:
            result = await self.refresh(
                socket,
                [self.message.pk, self.message.pk],
            )

            self.assertEqual(len(result["messages"]), 1)
        finally:
            await socket.disconnect()

    def test_refresh_excludes_other_conversations(self):
        foreign = Message.objects.create(
            conversation=self.group,
            sender=self.alice,
            body="Private group content",
        )

        async_to_sync(self.check_foreign_refresh)(foreign.pk)

    async def check_foreign_refresh(self, foreign_id):
        socket = await self.connect_socket()

        try:
            result = await self.refresh(
                socket,
                [self.message.pk, foreign_id],
            )

            self.assertEqual(
                [item["id"] for item in result["messages"]],
                [self.message.pk],
            )
        finally:
            await socket.disconnect()

    def test_refresh_rejects_invalid_batches(self):
        async_to_sync(self.check_invalid_batches)()

    async def check_invalid_batches(self):
        socket = await self.connect_socket()

        try:
            for invalid in (
                [],
                [True],
                [-1],
                ["1"],
                [1.5],
                [2 ** 63],
                list(range(1, 102)),
                None,
            ):
                result = await self.refresh(socket, invalid)
                self.assertEqual(result["type"], "error")
        finally:
            await socket.disconnect()

    def test_removed_member_cannot_refresh(self):
        async_to_sync(self.check_revoked_refresh)()

    async def check_revoked_refresh(self):
        socket = await self.connect_socket(group=True)

        try:
            await database_sync_to_async(remove_group_member)(
                self.group,
                self.alice,
                self.bob,
            )

            result = await self.refresh(
                socket,
                [self.message.pk],
            )

            self.assertNotEqual(
                result["type"],
                "message.refresh.result",
            )

            closed = await socket.receive_output(timeout=3)
            self.assertEqual(closed["code"], 4403)

        finally:
            await socket.disconnect()

    def test_live_edit_event(self):
        async_to_sync(self.check_live_change)("edited")

    def test_live_delete_event(self):
        async_to_sync(self.check_live_change)("deleted")

    async def check_live_change(self, action):
        socket = await self.connect_socket()

        try:
            await database_sync_to_async(
                self.apply_change
            )(action)

            result = await socket.receive_json_from(
                timeout=5,
            )

            self.assertEqual(
                result["type"],
                "message.changed",
            )

            self.assertEqual(result["action"], action)

            self.assertEqual(
                result["message"]["id"],
                self.message.pk,
            )

            if action == "edited":
                self.assertEqual(
                    result["message"]["body"],
                    "Live edited message",
                )
            else:
                self.assertFalse(
                    result["message"]["body"]
                )

        finally:
            await socket.disconnect()

    def apply_change(self, action):
        if action == "edited":
            message, _ = edit_message(
                self.direct,
                self.alice,
                self.message.pk,
                "Live edited message",
            )
        else:
            message, _ = delete_message_for_everyone(
                self.direct,
                self.alice,
                self.message.pk,
            )

        publish_message_change(message, action)

    def test_reply_uuid_cannot_be_reused_as_text(self):
        client_id = uuid.uuid4()

        reply_to_message(
            self.direct,
            self.alice,
            self.message.pk,
            "Reply content",
            client_id,
        )

        with self.assertRaises(ValidationError):
            send_message_with_ack(
                self.direct,
                self.alice,
                "Reply content",
                client_id,
            )

    def test_edited_uuid_cannot_be_reused_as_text(self):
        client_id = uuid.uuid4()

        message, _ = send_message_with_ack(
            self.direct,
            self.alice,
            "Initial text",
            client_id,
        )

        edit_message(
            self.direct,
            self.alice,
            message.pk,
            "Changed text",
        )

        with self.assertRaises(ValidationError):
            send_message_with_ack(
                self.direct,
                self.alice,
                "Changed text",
                client_id,
            )

    def test_attachment_notification_is_idempotent(self):
        message = Message.objects.create(
            conversation=self.direct,
            sender=self.alice,
            body="Attachment caption",
            has_attachment=True,
        )

        schedule_attachment_notification(message)
        schedule_attachment_notification(message)

        notifications = Notification.objects.filter(
            recipient=self.bob,
            event_key=f"chat:direct:message:{message.pk}",
        )

        self.assertEqual(notifications.count(), 1)

    def test_group_attachment_has_no_direct_notification(self):
        message = Message.objects.create(
            conversation=self.group,
            sender=self.alice,
            body="Group attachment",
            has_attachment=True,
        )

        schedule_attachment_notification(message)

        self.assertFalse(
            Notification.objects.filter(
                event_key=f"chat:direct:message:{message.pk}",
            ).exists()
        )
