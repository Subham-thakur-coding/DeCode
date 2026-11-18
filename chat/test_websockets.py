
from asgiref.sync import async_to_sync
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
    Test the chat WebSocket consumers using Channels'
    WebsocketCommunicator.

    These tests supply an authenticated user directly
    to the ASGI scope. Authentication middleware itself
    is not being tested here.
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

    def test_direct_members_can_connect(self):
        async_to_sync(self._test_direct_members_can_connect)()

    async def _test_direct_members_can_connect(self):
        communicator = self.make_communicator(
            self.alice,
            self.direct_path(),
        )

        try:
            connected, _ = await communicator.connect()

            self.assertTrue(connected)

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "connection.ready",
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
        communicator = self.make_communicator(
            self.bob,
            self.group_path(),
        )

        try:
            connected, _ = await communicator.connect()

            self.assertTrue(connected)

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "connection.ready",
            )
        finally:
            await communicator.disconnect()

    def test_group_nonmember_cannot_connect(self):
        async_to_sync(
            self._test_group_nonmember_cannot_connect
        )()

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
        alice_socket = self.make_communicator(
            self.alice,
            self.direct_path(),
        )

        bob_socket = self.make_communicator(
            self.bob,
            self.direct_path(),
        )

        try:
            alice_connected, _ = await alice_socket.connect()
            self.assertTrue(alice_connected)

            await alice_socket.receive_json_from(timeout=3)

            bob_connected, _ = await bob_socket.connect()
            self.assertTrue(bob_connected)

            await bob_socket.receive_json_from(timeout=3)

            await alice_socket.send_json_to(
                {
                    "type": "message.send",
                    "body": "Hello Bob!",
                }
            )

            alice_event = await alice_socket.receive_json_from(
                timeout=3,
            )

            bob_event = await bob_socket.receive_json_from(
                timeout=3,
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
        finally:
            await alice_socket.disconnect()
            await bob_socket.disconnect()

    def test_empty_websocket_message_rejected(self):
        async_to_sync(
            self._test_empty_websocket_message_rejected
        )()

    async def _test_empty_websocket_message_rejected(self):
        communicator = self.make_communicator(
            self.alice,
            self.group_path(),
        )

        try:
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

            await communicator.receive_json_from(timeout=3)

            await communicator.send_json_to(
                {
                    "type": "message.send",
                    "body": "   ",
                }
            )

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
        communicator = self.make_communicator(
            self.alice,
            self.group_path(),
        )

        try:
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

            await communicator.receive_json_from(timeout=3)

            await communicator.send_json_to(
                {
                    "type": "message.send",
                    "body": "A" * 5001,
                }
            )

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
        from channels.db import database_sync_to_async

        bob_socket = self.make_communicator(
            self.bob,
            self.group_path(),
        )

        try:
            connected, _ = await bob_socket.connect()
            self.assertTrue(connected)

            await bob_socket.receive_json_from(timeout=3)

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
            self.assertEqual(
                close_event["code"],
                4403,
            )
        finally:
            await bob_socket.disconnect()

    def test_invalid_event_type_rejected(self):
        async_to_sync(
            self._test_invalid_event_type_rejected
        )()

    async def _test_invalid_event_type_rejected(self):
        communicator = self.make_communicator(
            self.alice,
            self.group_path(),
        )

        try:
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

            await communicator.receive_json_from(timeout=3)

            await communicator.send_json_to(
                {
                    "type": "unknown.event",
                }
            )

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(response["type"], "error")
        finally:
            await communicator.disconnect()
