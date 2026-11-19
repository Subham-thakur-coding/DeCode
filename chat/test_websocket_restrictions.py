
import uuid

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async

from moderation.models import AccountRestriction

from .models import Message
from .test_websockets import ChatWebSocketTests


class ChatRestrictionWebSocketTests(ChatWebSocketTests):
    """
    Verify moderation restrictions through actual
    Chat WebSocket consumers.
    """

    @database_sync_to_async
    def restrict_user(self, user, restriction_type):
        return AccountRestriction.objects.create(
            user=user,
            restriction_type=restriction_type,
            reason="WebSocket restriction security test",
            issued_by=self.charlie,
        )

    @database_sync_to_async
    def message_count(self):
        return Message.objects.count()

    async def assert_restricted_send(
        self,
        communicator,
        body="Restricted WebSocket message",
    ):
        before = await self.message_count()

        await communicator.send_json_to({
            "type": "message.send",
            "body": body,
            "client_message_id": str(uuid.uuid4()),
        })

        response = await communicator.receive_json_from(
            timeout=3,
        )

        self.assertEqual(response["type"], "error")
        self.assertIn("restricted", response["message"].lower())

        after = await self.message_count()
        self.assertEqual(before, after)

    def test_chat_restriction_blocks_connected_direct_socket(self):
        async_to_sync(
            self._test_chat_restriction_blocks_connected_direct_socket
        )()

    async def _test_chat_restriction_blocks_connected_direct_socket(self):
        socket = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            await self.restrict_user(
                self.alice,
                AccountRestriction.RestrictionType.CHAT,
            )

            await self.assert_restricted_send(socket)
        finally:
            await socket.disconnect()

    def test_platform_restriction_blocks_connected_direct_socket(self):
        async_to_sync(
            self._test_platform_restriction_blocks_connected_direct_socket
        )()

    async def _test_platform_restriction_blocks_connected_direct_socket(self):
        socket = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            await self.restrict_user(
                self.alice,
                AccountRestriction.RestrictionType.PLATFORM,
            )

            await self.assert_restricted_send(socket)
        finally:
            await socket.disconnect()

    def test_chat_restriction_blocks_connected_group_socket(self):
        async_to_sync(
            self._test_chat_restriction_blocks_connected_group_socket
        )()

    async def _test_chat_restriction_blocks_connected_group_socket(self):
        socket = await self.connect_ready(
            self.alice,
            self.group_path(),
        )

        try:
            await self.restrict_user(
                self.alice,
                AccountRestriction.RestrictionType.CHAT,
            )

            await self.assert_restricted_send(socket)
        finally:
            await socket.disconnect()

    def test_restricted_user_can_reconnect_and_sync_history(self):
        async_to_sync(
            self._test_restricted_user_can_reconnect_and_sync_history
        )()

    async def _test_restricted_user_can_reconnect_and_sync_history(self):
        await self.create_messages(
            self.direct,
            self.bob,
            1,
        )

        await self.restrict_user(
            self.alice,
            AccountRestriction.RestrictionType.CHAT,
        )

        socket = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            await socket.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            response = await socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "message.sync.result",
            )
            self.assertEqual(len(response["messages"]), 1)

            await self.assert_restricted_send(socket)
        finally:
            await socket.disconnect()

    def test_unrestricted_participant_can_still_send(self):
        async_to_sync(
            self._test_unrestricted_participant_can_still_send
        )()

    async def _test_unrestricted_participant_can_still_send(self):
        await self.restrict_user(
            self.alice,
            AccountRestriction.RestrictionType.CHAT,
        )

        socket = await self.connect_ready(
            self.bob,
            self.direct_path(),
        )

        try:
            await socket.send_json_to({
                "type": "message.send",
                "body": "Allowed participant message",
                "client_message_id": str(uuid.uuid4()),
            })

            response = await socket.receive_json_from(
                timeout=3,
            )

            self.assertEqual(response["type"], "message.ack")
            self.assertTrue(response["created"])
            self.assertEqual(await self.message_count(), 1)
        finally:
            await socket.disconnect()
