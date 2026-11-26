from unittest.mock import patch

from django.test import TestCase

from . import test_message_actions
from .models import ConversationMember
from .message_actions import delete_message_for_everyone
from .realtime import (
    conversation_group_name,
    publish_message_change,
    get_message_change_payload,
)


class RealtimeMessageTests(TestCase):

    def setUp(self):

        test_message_actions.MessageActionTests.setUp(
            self
        )

    def test_group_name_matches_existing_consumer(self):

        self.assertEqual(
            conversation_group_name(self.conversation),
            f"decode_group_{self.conversation.pk}",
        )

    def test_event_published_after_commit(self):

        with patch(
            "chat.realtime.get_channel_layer"
        ) as layer_factory:

            with patch(
                "chat.realtime.async_to_sync"
            ) as sync:

                with self.captureOnCommitCallbacks(
                    execute=True
                ):

                    publish_message_change(
                        self.original,
                        "created",
                    )

                    sync.assert_not_called()

                sync.return_value.assert_called_once_with(
                    f"decode_group_{self.conversation.pk}",
                    {
                        "type": "chat.message_changed",
                        "conversation_id": self.conversation.pk,
                        "message_id": self.original.pk,
                        "action": "created",
                    },
                )

    def test_broadcast_failure_does_not_remove_message(self):

        with patch(
            "chat.realtime.get_channel_layer",
            side_effect=ConnectionError(
                "Simulated channel-layer outage"
            ),
        ):

            with self.captureOnCommitCallbacks(
                execute=True
            ):

                publish_message_change(
                    self.original,
                    "edited",
                )

        self.original.refresh_from_db()

        self.assertEqual(
            self.original.body,
            "Original message",
        )

    def test_invalid_action_rejected(self):

        with self.assertRaises(ValueError):

            publish_message_change(
                self.original,
                "unsupported",
            )

    def test_member_receives_current_message(self):

        payload = get_message_change_payload(
            self.conversation.pk,
            self.member,
            self.original.pk,
        )

        self.assertEqual(
            payload["body"],
            "Original message",
        )

        self.assertEqual(
            payload["sender_id"],
            self.sender.pk,
        )

    def test_outsider_receives_no_message(self):

        payload = get_message_change_payload(
            self.conversation.pk,
            self.outsider,
            self.original.pk,
        )

        self.assertIsNone(payload)

    def test_removed_member_receives_no_message(self):

        ConversationMember.objects.filter(
            conversation=self.conversation,
            user=self.member,
        ).delete()

        payload = get_message_change_payload(
            self.conversation.pk,
            self.member,
            self.original.pk,
        )

        self.assertIsNone(payload)

    def test_deleted_message_returns_tombstone(self):

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        payload = get_message_change_payload(
            self.conversation.pk,
            self.member,
            self.original.pk,
        )

        self.assertTrue(payload["is_deleted"])
        self.assertEqual(payload["body"], "")
        self.assertEqual(payload["attachments"], [])

    def test_wrong_conversation_returns_no_message(self):

        payload = get_message_change_payload(
            self.conversation.pk + 999999,
            self.member,
            self.original.pk,
        )

        self.assertIsNone(payload)

    def test_unknown_message_returns_no_payload(self):

        payload = get_message_change_payload(
            self.conversation.pk,
            self.member,
            self.original.pk + 999999,
        )

        self.assertIsNone(payload)
