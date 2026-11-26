
import json

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from asgiref.sync import async_to_sync

from django.core.exceptions import (
    RequestDataTooBig,
    ValidationError,
)
from django.test import SimpleTestCase

from chat.api_views import read_json
from chat.consumers import (
    BaseChatConsumer,
    MAX_DATABASE_ID,
    MAX_WEBSOCKET_MESSAGE_BYTES,
)
from chat.models import Conversation
from chat.realtime import publish_message_change
from chat.services import _schedule_chat_notification


class ChatRequestHardeningTests(SimpleTestCase):

    def request(self, body=b"{}", length=None):
        request = Mock()
        request.content_type = "application/json"
        request.META = {
            "CONTENT_LENGTH": (
                str(len(body))
                if length is None
                else length
            )
        }
        request.body = body
        return request

    def test_valid_json(self):
        self.assertEqual(
            read_json(self.request(b'{"body":"hello"}')),
            {"body": "hello"},
        )

    def test_oversized_declared_length(self):
        request = self.request(length="32769")

        with self.assertRaises(ValidationError):
            read_json(request)

    def test_invalid_declared_length(self):
        with self.assertRaises(ValidationError):
            read_json(self.request(length="invalid"))

    def test_negative_declared_length(self):
        with self.assertRaises(ValidationError):
            read_json(self.request(length="-1"))

    def test_actual_body_limit(self):
        with self.assertRaises(ValidationError):
            read_json(
                self.request(b"x" * 32769, length="1")
            )

    def test_django_body_limit(self):
        request = self.request()

        with patch.object(
            type(request),
            "body",
            new_callable=__import__(
                "unittest.mock", fromlist=["PropertyMock"]
            ).PropertyMock,
            create=True,
        ) as body:
            body.side_effect = RequestDataTooBig()

            with self.assertRaises(ValidationError):
                read_json(request)

    def test_deeply_nested_json(self):
        raw = b"[" * 2000 + b"]" * 2000

        with self.assertRaises(ValidationError):
            read_json(self.request(raw))

    def test_non_object_json(self):
        with self.assertRaises(ValidationError):
            read_json(self.request(b"[]"))

    def consumer(self):
        consumer = BaseChatConsumer()
        consumer.send_error = AsyncMock()
        consumer.receive_json = AsyncMock()
        return consumer

    def test_oversized_websocket_text(self):
        consumer = self.consumer()

        async_to_sync(consumer.receive)(
            text_data="x" * (
                MAX_WEBSOCKET_MESSAGE_BYTES + 1
            )
        )

        consumer.send_error.assert_awaited_once()
        consumer.receive_json.assert_not_awaited()

    def test_websocket_utf8_byte_limit(self):
        consumer = self.consumer()

        async_to_sync(consumer.receive)(
            text_data="??" * 20000
        )

        consumer.send_error.assert_awaited_once()
        consumer.receive_json.assert_not_awaited()

    def test_binary_websocket_message(self):
        consumer = self.consumer()

        async_to_sync(consumer.receive)(
            bytes_data=b"binary"
        )

        consumer.send_error.assert_awaited_once()
        consumer.receive_json.assert_not_awaited()

    def test_deep_websocket_json(self):
        consumer = self.consumer()

        async_to_sync(consumer.receive)(
            text_data="[" * 2000 + "]" * 2000
        )

        consumer.send_error.assert_awaited_once()
        consumer.receive_json.assert_not_awaited()

    def test_invalid_websocket_encoding(self):
        consumer = self.consumer()

        async_to_sync(consumer.receive)(
            text_data=chr(0xD800)
        )

        consumer.send_error.assert_awaited_once()
        consumer.receive_json.assert_not_awaited()

    def test_valid_unicode_websocket_message(self):
        consumer = self.consumer()

        payload = {
            "type": "message.send",
            "body": "??" * 5000,
        }

        async_to_sync(consumer.receive)(
            text_data=json.dumps(payload)
        )

        consumer.receive_json.assert_awaited_once_with(
            payload
        )
        consumer.send_error.assert_not_awaited()

    def test_sync_cursor_overflow(self):
        consumer = self.consumer()
        consumer.fetch_messages_after = AsyncMock()

        async_to_sync(consumer.handle_message_sync)(
            {"after_id": MAX_DATABASE_ID + 1}
        )

        consumer.send_error.assert_awaited_once()
        consumer.fetch_messages_after.assert_not_awaited()

    def test_sync_cursor_upper_boundary(self):
        consumer = self.consumer()
        consumer.send_json = AsyncMock()

        consumer.fetch_messages_after = AsyncMock(
            return_value={
                "success": True,
                "messages": [],
                "next_after_id": MAX_DATABASE_ID,
                "has_more": False,
            }
        )

        async_to_sync(consumer.handle_message_sync)(
            {"after_id": MAX_DATABASE_ID}
        )

        consumer.fetch_messages_after.assert_awaited_once_with(
            MAX_DATABASE_ID
        )

    def test_notification_failure_isolated(self):
        callbacks = []

        with patch(
            "chat.services.transaction.on_commit",
            side_effect=callbacks.append,
        ):
            _schedule_chat_notification(
                recipient_id=1,
                actor_id=2,
                notification_type="test",
                title="Test",
                message="Test",
                target_url="/",
                event_key="test",
            )

        self.assertEqual(len(callbacks), 1)

        with patch(
            "chat.services.User.objects.filter",
            side_effect=RuntimeError("private error"),
        ):
            with self.assertLogs(
                "chat.services", level="WARNING"
            ) as logs:
                callbacks[0]()

        self.assertNotIn(
            "private error", " ".join(logs.output)
        )

    def test_attachment_notification_does_not_block_broadcast(self):
        conversation = SimpleNamespace(
            pk=1,
            conversation_type=Conversation.Type.DIRECT,
        )

        message = SimpleNamespace(
            pk=2,
            conversation_id=1,
            conversation=conversation,
            has_attachment=True,
        )

        callbacks = []

        with patch(
            "chat.realtime.schedule_attachment_notification",
            side_effect=RuntimeError("private error"),
        ):
            with patch(
                "chat.realtime.transaction.on_commit",
                side_effect=callbacks.append,
            ):
                publish_message_change(message, "created")

        self.assertEqual(len(callbacks), 1)

        layer = SimpleNamespace(group_send=AsyncMock())

        with patch(
            "chat.realtime.get_channel_layer",
            return_value=layer,
        ):
            callbacks[0]()

        layer.group_send.assert_awaited_once()
