
"""
Regression tests for DeCode WebSocket reliability.

Reuse existing chat test setup without inheriting or
rediscovering the original WebSocket test methods.

Tests cover:
1. Malformed JSON handling.
2. Channel-layer failure during connection.
3. Channel-layer failure during message broadcasting.
4. Channel-layer failure during disconnect cleanup.
"""

from unittest.mock import patch
from uuid import uuid4

from asgiref.sync import async_to_sync

from channels.layers import get_channel_layer
from django.test import TransactionTestCase, override_settings

from . import test_websockets as websocket_test_helpers


TEST_CHANNEL_LAYERS = websocket_test_helpers.TEST_CHANNEL_LAYERS


@override_settings(CHANNEL_LAYERS=TEST_CHANNEL_LAYERS)
class ChatWebSocketReliabilityTests(TransactionTestCase):
    """
    Independent reliability tests for DeCode chat WebSockets.
    """

    def setUp(self):
        websocket_test_helpers.ChatWebSocketTests.setUp(self)

    def make_communicator(self, user, path):
        return (
            websocket_test_helpers.ChatWebSocketTests.make_communicator(
                self,
                user,
                path,
            )
        )

    def direct_path(self):
        return (
            websocket_test_helpers.ChatWebSocketTests.direct_path(
                self
            )
        )

    def group_path(self):
        return (
            websocket_test_helpers.ChatWebSocketTests.group_path(
                self
            )
        )

    async def connect_ready(self, user, path):
        return await (
            websocket_test_helpers.ChatWebSocketTests.connect_ready(
                self,
                user,
                path,
            )
        )

    # ==========================================================
    # TEST 1 - MALFORMED JSON
    # ==========================================================

    def test_malformed_json_returns_error_and_keeps_connection(self):
        async_to_sync(
            self._test_malformed_json_returns_error_and_keeps_connection
        )()

    async def _test_malformed_json_returns_error_and_keeps_connection(self):
        """
        Malformed JSON should return a friendly error
        without breaking an authorized connection.
        """

        communicator = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        try:
            await communicator.send_to(
                text_data='{"type": "message.send", invalid-json'
            )

            response = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                response["type"],
                "error",
            )

            self.assertIn(
                "invalid",
                response["message"].lower(),
            )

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
            try:
                await communicator.disconnect()
            except Exception:
                pass

    # ==========================================================
    # TEST 2 - CHANNEL-LAYER CONNECTION FAILURE
    # ==========================================================

    def test_channel_layer_failure_during_connect(self):
        async_to_sync(
            self._test_channel_layer_failure_during_connect
        )()

    async def _test_channel_layer_failure_during_connect(self):
        """
        A group_add failure should close the WebSocket
        gracefully with code 1011.
        """

        channel_layer = get_channel_layer()

        communicator = self.make_communicator(
            self.alice,
            self.direct_path(),
        )

        async def failing_group_add(group, channel):
            raise ConnectionError(
                "Simulated channel-layer outage"
            )

        try:
            with patch.object(
                channel_layer,
                "group_add",
                failing_group_add,
            ):
                connected, close_code = await communicator.connect(
                    timeout=3,
                )

                self.assertFalse(
                    connected,
                    "Connection should be rejected when "
                    "the channel layer is unavailable.",
                )

                self.assertEqual(
                    close_code,
                    1011,
                    "Expected WebSocket close code 1011.",
                )

        finally:
            try:
                await communicator.disconnect(timeout=2)
            except Exception:
                pass

    # ==========================================================
    # TEST 3 - CHANNEL-LAYER BROADCAST FAILURE
    # ==========================================================

    def test_broadcast_failure_preserves_saved_message(self):
        async_to_sync(
            self._test_broadcast_failure_preserves_saved_message
        )()

    async def _test_broadcast_failure_preserves_saved_message(self):
        """
        A broadcast failure must not lose an already saved
        message or permanently break the sender's connection.
        """

        communicator = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        channel_layer = get_channel_layer()
        client_message_id = str(uuid4())
        message_body = "Broadcast failure recovery test"

        async def failing_group_send(group, message):
            raise ConnectionError(
                "Simulated broadcast outage"
            )

        try:
            with patch.object(
                channel_layer,
                "group_send",
                failing_group_send,
            ):
                await communicator.send_json_to({
                    "type": "message.send",
                    "body": message_body,
                    "client_message_id": client_message_id,
                })

                acknowledgement = (
                    await communicator.receive_json_from(
                        timeout=3,
                    )
                )

                self.assertEqual(
                    acknowledgement["type"],
                    "message.ack",
                )

                self.assertTrue(
                    acknowledgement["created"],
                )

                self.assertEqual(
                    acknowledgement["client_message_id"],
                    client_message_id,
                )

                self.assertEqual(
                    acknowledgement["message"]["body"],
                    message_body,
                )

            await communicator.send_json_to({
                "type": "message.sync",
                "after_id": 0,
            })

            sync_result = await communicator.receive_json_from(
                timeout=3,
            )

            self.assertEqual(
                sync_result["type"],
                "message.sync.result",
            )

            matching_messages = [
                message
                for message in sync_result["messages"]
                if message["client_message_id"]
                == client_message_id
            ]

            self.assertEqual(
                len(matching_messages),
                1,
                "The saved message should appear exactly once.",
            )

            self.assertEqual(
                matching_messages[0]["body"],
                message_body,
            )

        finally:
            try:
                await communicator.disconnect(timeout=2)
            except Exception:
                pass

    # ==========================================================
    # TEST 4 - CHANNEL-LAYER DISCONNECT FAILURE
    # ==========================================================

    def test_channel_layer_failure_during_disconnect(self):
        async_to_sync(
            self._test_channel_layer_failure_during_disconnect
        )()

    async def _test_channel_layer_failure_during_disconnect(self):
        """
        A group_discard failure during disconnect should
        be logged and must not crash the consumer.
        """

        channel_layer = get_channel_layer()

        communicator = await self.connect_ready(
            self.alice,
            self.direct_path(),
        )

        async def failing_group_discard(group, channel):
            raise ConnectionError(
                "Simulated disconnect cleanup outage"
            )

        try:
            with patch.object(
                channel_layer,
                "group_discard",
                failing_group_discard,
            ):
                # This should finish without raising an exception
                # once the consumer handles cleanup failures.
                await communicator.disconnect(timeout=3)

        finally:
            # Ensure the communicator task is cleaned up,
            # even if the regression test fails.
            try:
                await communicator.wait(timeout=2)
            except Exception:
                pass
