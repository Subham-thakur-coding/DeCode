
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from moderation.models import AccountRestriction

from .models import Conversation, ConversationMember, Message
from .services import (
    add_group_member,
    can_access_conversation,
    create_group_conversation,
    get_or_create_direct_conversation,
    remove_group_member,
    send_message,
    send_message_with_ack,
)
from .tests import ChatTestBase


class ChatAccountRestrictionTests(ChatTestBase):
    """
    Verify that moderation restrictions protect Chat write
    operations without deleting conversation history.
    """

    def restrict(
        self,
        user,
        restriction_type=AccountRestriction.RestrictionType.CHAT,
        *,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user,
            restriction_type=restriction_type,
            reason="Chat restriction security test",
            issued_by=self.david,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.david if revoked else None,
        )

    def test_chat_restriction_blocks_direct_message(self):
        conversation = self.make_direct()
        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.alice,
                "Blocked message",
            )

        self.assertEqual(Message.objects.count(), 0)

    def test_platform_restriction_blocks_direct_message(self):
        conversation = self.make_direct()

        self.restrict(
            self.alice,
            AccountRestriction.RestrictionType.PLATFORM,
        )

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.alice,
                "Blocked by platform restriction",
            )

        self.assertEqual(Message.objects.count(), 0)

    def test_chat_restriction_blocks_new_direct_conversation(self):
        self.connect_users(self.alice, self.bob)
        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )

        self.assertEqual(Conversation.objects.count(), 0)

    def test_chat_restriction_blocks_existing_direct_reopen(self):
        conversation = self.make_direct()
        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )

        self.assertTrue(
            Conversation.objects.filter(
                pk=conversation.pk,
            ).exists()
        )

    def test_chat_restriction_blocks_group_creation(self):
        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            create_group_conversation(
                creator=self.alice,
                title="Restricted group",
            )

        self.assertFalse(
            Conversation.objects.filter(
                conversation_type=Conversation.Type.GROUP,
            ).exists()
        )

    def test_platform_restriction_blocks_group_creation(self):
        self.restrict(
            self.alice,
            AccountRestriction.RestrictionType.PLATFORM,
        )

        with self.assertRaises(ValidationError):
            create_group_conversation(
                creator=self.alice,
                title="Platform restricted group",
            )

    def test_chat_restriction_blocks_adding_group_member(self):
        group = self.make_group()
        self.connect_users(self.alice, self.bob)
        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            add_group_member(
                group,
                self.alice,
                self.bob,
            )

        self.assertFalse(
            ConversationMember.objects.filter(
                conversation=group,
                user=self.bob,
            ).exists()
        )

    def test_chat_restriction_blocks_removing_group_member(self):
        self.connect_users(self.alice, self.bob)
        group = self.make_group(invited_users=[self.bob])

        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            remove_group_member(
                group,
                self.alice,
                self.bob,
            )

        self.assertTrue(
            ConversationMember.objects.filter(
                conversation=group,
                user=self.bob,
            ).exists()
        )

    def test_restricted_user_retains_existing_read_access(self):
        conversation = self.make_direct()
        self.restrict(self.alice)

        self.assertTrue(
            can_access_conversation(
                conversation,
                self.alice,
            )
        )

    def test_existing_messages_remain_intact(self):
        conversation = self.make_direct()

        original = send_message(
            conversation,
            self.alice,
            "Existing conversation history",
        )

        self.restrict(self.alice)

        self.assertTrue(
            Message.objects.filter(
                pk=original.pk,
                body="Existing conversation history",
            ).exists()
        )

        self.assertTrue(
            can_access_conversation(
                conversation,
                self.alice,
            )
        )

    def test_expired_chat_restriction_does_not_block_message(self):
        conversation = self.make_direct()

        self.restrict(
            self.alice,
            expires_at=timezone.now() - timedelta(days=1),
        )

        message = send_message(
            conversation,
            self.alice,
            "Allowed after expiration",
        )

        self.assertIsNotNone(message.pk)

    def test_revoked_chat_restriction_does_not_block_message(self):
        conversation = self.make_direct()

        self.restrict(
            self.alice,
            revoked=True,
        )

        message = send_message(
            conversation,
            self.alice,
            "Allowed after revocation",
        )

        self.assertIsNotNone(message.pk)

    def test_community_restriction_does_not_block_chat(self):
        conversation = self.make_direct()

        self.restrict(
            self.alice,
            AccountRestriction.RestrictionType.COMMUNITY,
        )

        message = send_message(
            conversation,
            self.alice,
            "Chat is still allowed",
        )

        self.assertIsNotNone(message.pk)

    def test_projects_restriction_does_not_block_chat(self):
        conversation = self.make_direct()

        self.restrict(
            self.alice,
            AccountRestriction.RestrictionType.PROJECTS,
        )

        message = send_message(
            conversation,
            self.alice,
            "Projects restriction does not block chat",
        )

        self.assertIsNotNone(message.pk)

    def test_restricted_message_retry_cannot_bypass_check(self):
        conversation = self.make_direct()
        client_message_id = uuid.uuid4()

        original, created = send_message_with_ack(
            conversation,
            self.alice,
            "Original message",
            client_message_id,
        )

        self.assertTrue(created)

        self.restrict(self.alice)

        with self.assertRaises(ValidationError):
            send_message_with_ack(
                conversation,
                self.alice,
                "Original message",
                client_message_id,
            )

        self.assertEqual(
            Message.objects.filter(
                pk=original.pk,
            ).count(),
            1,
        )

    def test_unrestricted_user_can_send_message(self):
        conversation = self.make_direct()

        message = send_message(
            conversation,
            self.alice,
            "Normal message",
        )

        self.assertEqual(
            Message.objects.filter(
                pk=message.pk,
            ).count(),
            1,
        )

    def test_other_participant_can_still_send(self):
        conversation = self.make_direct()
        self.restrict(self.alice)

        message = send_message(
            conversation,
            self.bob,
            "Message from unrestricted participant",
        )

        self.assertEqual(message.sender, self.bob)
