
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import InMemoryChannelLayer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings

from connections.models import Connection
from connections.services import remove_connection

from .models import Message
from .routing import websocket_urlpatterns
from .services import (
    can_access_conversation,
    get_or_create_direct_conversation,
)


User = get_user_model()


TEST_CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}


@override_settings(CHANNEL_LAYERS=TEST_CHANNEL_LAYERS)
class DirectConnectionRevocationTests(TransactionTestCase):
    """
    Verify direct-chat authorization after an accepted
    developer connection is removed.

    Authentication is injected into the ASGI test scope.
    These tests do not exercise session middleware.
    """

    def setUp(self):
        self.alice = User.objects.create_user(
            email="revoke-alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )

        self.bob = User.objects.create_user(
            email="revoke-bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )

        self.connection = Connection.objects.create(
            sender=self.alice,
            receiver=self.bob,
            status=Connection.Status.ACCEPTED,
        )

        self.conversation, _ = (
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )
        )

        self.application = URLRouter(
            websocket_urlpatterns
        )

    def make_communicator(self, user):
        communicator = WebsocketCommunicator(
            self.application,
            (
                f"/ws/chat/direct/"
                f"{self.conversation.pk}/"
            ),
        )

        communicator.scope["user"] = user
        return communicator

    async def connect_ready(self, user):
        communicator = self.make_communicator(user)

        connected, _ = await communicator.connect()

        self.assertTrue(connected)

        response = await communicator.receive_json_from(
            timeout=3,
        )

        self.assertEqual(
            response["type"],
            "connection.ready",
        )

        return communicator

    @database_sync_to_async
    def revoke_connection(self):
        remove_connection(
            self.connection,
            self.alice,
        )

    @database_sync_to_async
    def connection_exists(self):
        return Connection.objects.filter(
            pk=self.connection.pk,
        ).exists()

    @database_sync_to_async
    def users_can_access(self):
        return (
            can_access_conversation(
                self.conversation,
                self.alice,
            ),
            can_access_conversation(
                self.conversation,
                self.bob,
            ),
        )

    @database_sync_to_async
    def message_count(self):
        return Message.objects.filter(
            conversation=self.conversation,
        ).count()

    def test_revocation_blocks_direct_message_sync(self):
        async_to_sync(
            self._test_revocation_blocks_direct_message_sync
        )()

    async def _test_revocation_blocks_direct_message_sync(self):
        socket = await self.connect_ready(
            self.bob
        )

        try:
            await self.revoke_connection()

            self.assertFalse(
                await self.connection_exists()
            )

            alice_access, bob_access = (
                await self.users_can_access()
            )

            self.assertFalse(alice_access)
            self.assertFalse(bob_access)

            await socket.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "error",
            )

            close_event = await socket.receive_output(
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
            await socket.disconnect()

    def test_revocation_blocks_direct_message_send(self):
        async_to_sync(
            self._test_revocation_blocks_direct_message_send
        )()

    async def _test_revocation_blocks_direct_message_send(self):
        socket = await self.connect_ready(
            self.alice
        )

        try:
            await self.revoke_connection()

            await socket.send_json_to({
                "type": "message.send",
                "body": "This must not be saved.",
            })

            response = await socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "error",
            )

            close_event = await socket.receive_output(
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

            self.assertEqual(
                await self.message_count(),
                0,
            )

        finally:
            await socket.disconnect()

    def test_revoked_connection_cannot_open_new_socket(self):
        async_to_sync(
            self._test_revoked_connection_cannot_open_new_socket
        )()

    async def _test_revoked_connection_cannot_open_new_socket(self):
        await self.revoke_connection()

        for user in (self.alice, self.bob):
            socket = self.make_communicator(user)

            connected, close_code = (
                await socket.connect()
            )

            self.assertFalse(connected)
            self.assertEqual(close_code, 4403)

            await socket.wait(timeout=3)
