
import uuid

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings

from connections.models import Connection

from .models import Conversation, Message
from .routing import websocket_urlpatterns
from .services import (
    create_group_conversation,
    get_or_create_direct_conversation,
    remove_group_member,
)


User = get_user_model()


TEST_CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}


@override_settings(CHANNEL_LAYERS=TEST_CHANNEL_LAYERS)
class ChatWebSocketTests(TransactionTestCase):
    """
    Test authenticated chat WebSocket consumers.

    These tests inject authenticated users directly into
    ASGI scopes. Authentication middleware itself is not
    tested here.
    """

    def setUp(self):
        self.alice = User.objects.create_user(
            email="ws-alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )

        self.bob = User.objects.create_user(
            email="ws-bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )

        self.charlie = User.objects.create_user(
            email="ws-charlie@example.com",
            password="TestPassword123!",
            first_name="Charlie",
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
            title="WebSocket Test Group",
            invited_users=[self.bob],
        )

        self.application = URLRouter(websocket_urlpatterns)

    def make_communicator(self, user, path):
        communicator = WebsocketCommunicator(
            self.application,
            path,
        )
        communicator.scope["user"] = user
        return communicator

    def direct_path(self):
        return f"/ws/chat/direct/{self.direct.pk}/"

    def group_path(self):
        return f"/ws/chat/groups/{self.group.pk}/"

    async def connect_ready(self, user, path):
        communicator = self.make_communicator(user, path)

        connected, _ = await communicator.connect()
        self.assertTrue(connected)

        ready = await communicator.receive_json_from(timeout=3)
        self.assertEqual(ready["type"], "connection.ready")

        return communicator

    @database_sync_to_async
    def create_messages(self, conversation, sender, count):
        messages = []

        for index in range(count):
            message = Message.objects.create(
                conversation=conversation,
                sender=sender,
                body=f"History message {index + 1}",
            )
            messages.append(message.pk)

        return messages

    def test_direct_members_can_connect(self):
        async_to_sync(self._test_direct_members_can_connect)()

    async def _test_direct_members_can_connect(self):
        communicator = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            self.assertTrue(
                communicator.output_queue.empty()
            )
        finally:
            await communicator.disconnect()

    def test_nonmember_cannot_connect_to_direct_chat(self):
        async_to_sync(
            self._test_nonmember_cannot_connect_to_direct_chat
        )()

    async def _test_nonmember_cannot_connect_to_direct_chat(self):
        communicator = self.make_communicator(
            self.charlie,
            self.direct_path(),
        )

        connected, close_code = await communicator.connect()

        self.assertFalse(connected)
        self.assertEqual(close_code, 4403)

        await communicator.wait(timeout=3)

    def test_group_member_can_connect(self):
        async_to_sync(self._test_group_member_can_connect)()

    async def _test_group_member_can_connect(self):
        communicator = await self.connect_ready(
            self.bob,
            self.group_path(),
        )

        try:
            self.assertTrue(
                communicator.output_queue.empty()
            )
        finally:
            await communicator.disconnect()

    def test_group_nonmember_cannot_connect(self):
        async_to_sync(self._test_group_nonmember_cannot_connect)()

    async def _test_group_nonmember_cannot_connect(self):
        communicator = self.make_communicator(
            self.charlie,
            self.group_path(),
        )

        connected, close_code = await communicator.connect()

        self.assertFalse(connected)
        self.assertEqual(close_code, 4403)

        await communicator.wait(timeout=3)

    def test_direct_message_broadcast(self):
        async_to_sync(self._test_direct_message_broadcast)()

    async def _test_direct_message_broadcast(self):
        alice_socket = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        bob_socket = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            client_id = str(uuid.uuid4())

            await alice_socket.send_json_to({
                "type": "message.send",
                "body": "Hello Bob!",
                "client_message_id": client_id,
            })

            acknowledgement = (
                await alice_socket.receive_json_from(timeout=3)
            )

            self.assertEqual(
                acknowledgement["type"],
                "message.ack",
            )
            self.assertTrue(acknowledgement["created"])
            self.assertEqual(
                acknowledgement["client_message_id"],
                client_id,
            )
            self.assertEqual(
                acknowledgement["message"]["body"],
                "Hello Bob!",
            )

            alice_event = (
                await alice_socket.receive_json_from(timeout=3)
            )

            bob_event = (
                await bob_socket.receive_json_from(timeout=3)
            )

            self.assertEqual(
                alice_event["type"],
                "message.new",
            )
            self.assertEqual(
                bob_event["type"],
                "message.new",
            )
            self.assertEqual(
                alice_event["message"]["body"],
                "Hello Bob!",
            )
            self.assertEqual(
                bob_event["message"]["body"],
                "Hello Bob!",
            )
            self.assertEqual(
                bob_event["message"]["sender_id"],
                self.alice.pk,
            )
            self.assertEqual(
                bob_event["message"]["sender_name"],
                "Alice",
            )

            count = await database_sync_to_async(
                Message.objects.filter(
                    conversation=self.direct,
                ).count
            )()

            self.assertEqual(count, 1)

        finally:
            await alice_socket.disconnect()
            await bob_socket.disconnect()

    def test_duplicate_message_retry_is_idempotent(self):
        async_to_sync(
            self._test_duplicate_message_retry_is_idempotent
        )()

    async def _test_duplicate_message_retry_is_idempotent(self):
        alice_socket = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        bob_socket = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            client_id = str(uuid.uuid4())

            payload = {
                "type": "message.send",
                "body": "Send only once",
                "client_message_id": client_id,
            }

            await alice_socket.send_json_to(payload)

            first_ack = await alice_socket.receive_json_from(
                timeout=3,
            )
            self.assertEqual(first_ack["type"], "message.ack")
            self.assertTrue(first_ack["created"])

            first_broadcast = (
                await alice_socket.receive_json_from(timeout=3)
            )
            recipient_broadcast = (
                await bob_socket.receive_json_from(timeout=3)
            )

            self.assertEqual(
                first_broadcast["type"],
                "message.new",
            )
            self.assertEqual(
                recipient_broadcast["type"],
                "message.new",
            )

            await alice_socket.send_json_to(payload)

            retry_ack = await alice_socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(retry_ack["type"], "message.ack")
            self.assertFalse(retry_ack["created"])
            self.assertEqual(
                first_ack["message"]["id"],
                retry_ack["message"]["id"],
            )

            count = await database_sync_to_async(
                Message.objects.filter(
                    conversation=self.direct,
                    sender=self.alice,
                ).count
            )()

            self.assertEqual(count, 1)

            self.assertTrue(alice_socket.output_queue.empty())
            self.assertTrue(bob_socket.output_queue.empty())

        finally:
            await alice_socket.disconnect()
            await bob_socket.disconnect()

    def test_empty_websocket_message_rejected(self):
        async_to_sync(
            self._test_empty_websocket_message_rejected
        )()

    async def _test_empty_websocket_message_rejected(self):
        communicator = await self.connect_ready(
            self.alice,
            self.group_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.send",
                "body": "   ",
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(response["type"], "error")

        finally:
            await communicator.disconnect()

    def test_oversized_websocket_message_rejected(self):
        async_to_sync(
            self._test_oversized_websocket_message_rejected
        )()

    async def _test_oversized_websocket_message_rejected(self):
        communicator = await self.connect_ready(
            self.alice,
            self.group_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.send",
                "body": "A" * 5001,
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(response["type"], "error")

        finally:
            await communicator.disconnect()

    def test_removed_member_socket_is_revoked(self):
        async_to_sync(
            self._test_removed_member_socket_is_revoked
        )()

    async def _test_removed_member_socket_is_revoked(self):
        bob_socket = await self.connect_ready(
            self.bob,
            self.group_path(),
        )

        try:
            await database_sync_to_async(
                remove_group_member
            )(
                self.group,
                self.alice,
                self.bob,
            )

            channel_layer = get_channel_layer()

            await channel_layer.group_send(
                f"decode_group_{self.group.pk}",
                {
                    "type": "chat.membership_changed",
                },
            )

            response = await bob_socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "membership.revoked",
            )

            close_event = await bob_socket.receive_output(
                timeout=3,
            )

            self.assertEqual(
                close_event["type"],
                "websocket.close",
            )
            self.assertEqual(close_event["code"], 4403)

        finally:
            await bob_socket.disconnect()

    def test_invalid_event_type_rejected(self):
        async_to_sync(
            self._test_invalid_event_type_rejected
        )()

    async def _test_invalid_event_type_rejected(self):
        communicator = await self.connect_ready(
            self.alice,
            self.group_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "unknown.event",
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(response["type"], "error")

        finally:
            await communicator.disconnect()

    # ======================================================
    # MESSAGE SYNCHRONIZATION TESTS
    # ======================================================

    def test_direct_message_sync_returns_missed_messages(self):
        async_to_sync(
            self._test_direct_message_sync_returns_missed_messages
        )()

    async def _test_direct_message_sync_returns_missed_messages(self):
        ids = await self.create_messages(
            self.direct,
            self.alice,
            3,
        )

        communicator = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": ids[0],
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "message.sync.result",
            )
            self.assertEqual(
                [item["id"] for item in response["messages"]],
                ids[1:],
            )
            self.assertEqual(
                response["next_after_id"],
                ids[-1],
            )
            self.assertFalse(response["has_more"])

        finally:
            await communicator.disconnect()

    def test_group_message_sync_returns_missed_messages(self):
        async_to_sync(
            self._test_group_message_sync_returns_missed_messages
        )()

    async def _test_group_message_sync_returns_missed_messages(self):
        ids = await self.create_messages(
            self.group,
            self.alice,
            4,
        )

        communicator = await self.connect_ready(
            self.bob,
            self.group_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "message.sync.result",
            )
            self.assertEqual(
                [item["id"] for item in response["messages"]],
                ids,
            )
            self.assertFalse(response["has_more"])

            self.assertEqual(
                response["messages"][0]["sender_name"],
                "Alice",
            )

        finally:
            await communicator.disconnect()

    def test_message_sync_paginates_history(self):
        async_to_sync(
            self._test_message_sync_paginates_history
        )()

    async def _test_message_sync_paginates_history(self):
        ids = await self.create_messages(
            self.direct,
            self.alice,
            105,
        )

        communicator = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            first = await communicator.receive_json_from(
                timeout=5,
            )

            self.assertEqual(
                first["type"],
                "message.sync.result",
            )
            self.assertEqual(len(first["messages"]), 100)
            self.assertTrue(first["has_more"])
            self.assertEqual(
                first["next_after_id"],
                ids[99],
            )

            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": first["next_after_id"],
            })

            second = await communicator.receive_json_from(
                timeout=5,
            )

            self.assertEqual(
                second["type"],
                "message.sync.result",
            )
            self.assertEqual(len(second["messages"]), 5)
            self.assertFalse(second["has_more"])

            all_ids = [
                item["id"]
                for item in (
                    first["messages"] + second["messages"]
                )
            ]

            self.assertEqual(all_ids, ids)
            self.assertEqual(len(set(all_ids)), 105)

        finally:
            await communicator.disconnect()

    def test_message_sync_rejects_invalid_cursor(self):
        async_to_sync(
            self._test_message_sync_rejects_invalid_cursor
        )()

    async def _test_message_sync_rejects_invalid_cursor(self):
        communicator = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            for invalid_cursor in (
                -1,
                "0",
                1.5,
                True,
                None,
            ):
                await communicator.send_json_to({
                    "type": "message.sync",
                    "after_id": invalid_cursor,
                })

                response = await communicator.receive_json_from(
                    timeout=3,
                )

                self.assertEqual(response["type"], "error")

            # Invalid requests must not permanently break
            # an otherwise authorized connection.
            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "message.sync.result",
            )

        finally:
            await communicator.disconnect()

    def test_removed_member_cannot_sync_group_history(self):
        async_to_sync(
            self._test_removed_member_cannot_sync_group_history
        )()

    async def _test_removed_member_cannot_sync_group_history(self):
        await self.create_messages(
            self.group,
            self.alice,
            2,
        )

        bob_socket = await self.connect_ready(
            self.bob,
            self.group_path(),
        )

        try:
            await database_sync_to_async(
                remove_group_member
            )(
                self.group,
                self.alice,
                self.bob,
            )

            await bob_socket.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await bob_socket.receive_json_from(
                timeout=3,
            )

            self.assertNotEqual(
                response["type"],
                "message.sync.result",
            )

            self.assertIn(
                response["type"],
                ("error", "membership.revoked"),
            )

            close_event = await bob_socket.receive_output(
                timeout=3,
            )

            self.assertEqual(
                close_event["type"],
                "websocket.close",
            )
            self.assertEqual(close_event["code"], 4403)

        finally:
            await bob_socket.disconnect()

    def test_sync_only_returns_current_conversation_messages(self):
        async_to_sync(
            self._test_sync_only_returns_current_conversation_messages
        )()

    async def _test_sync_only_returns_current_conversation_messages(self):
        direct_ids = await self.create_messages(
            self.direct,
            self.alice,
            2,
        )

        await self.create_messages(
            self.group,
            self.alice,
            3,
        )

        communicator = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "message.sync.result",
            )

            self.assertEqual(
                [item["id"] for item in response["messages"]],
                direct_ids,
            )

            self.assertTrue(
                all(
                    item["conversation_id"] == self.direct.pk
                    for item in response["messages"]
                )
            )

        finally:
            await communicator.disconnect()
