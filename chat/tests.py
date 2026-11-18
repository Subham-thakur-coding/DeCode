
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from connections.models import Connection

from .models import Conversation, ConversationMember, Message
from .services import (
    add_group_member,
    can_access_conversation,
    create_group_conversation,
    get_or_create_direct_conversation,
    remove_group_member,
    require_accepted_connection,
    send_message,
)


User = get_user_model()


class ChatTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
            last_name="Developer",
        )
        cls.bob = User.objects.create_user(
            email="bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
            last_name="Developer",
        )
        cls.charlie = User.objects.create_user(
            email="charlie@example.com",
            password="TestPassword123!",
        )
        cls.david = User.objects.create_user(
            email="david@example.com",
            password="TestPassword123!",
        )

    def connect_users(
        self,
        sender,
        receiver,
        status=Connection.Status.ACCEPTED,
    ):
        return Connection.objects.create(
            sender=sender,
            receiver=receiver,
            status=status,
        )

    def make_direct(self, first=None, second=None):
        first = first or self.alice
        second = second or self.bob

        self.connect_users(first, second)

        conversation, _ = get_or_create_direct_conversation(
            first,
            second,
        )
        return conversation

    def make_group(self, invited_users=None):
        return create_group_conversation(
            creator=self.alice,
            title="DeCode Test Group",
            invited_users=invited_users,
        )


class DirectConversationTests(ChatTestBase):

    def test_accepted_connection_can_start_direct_chat(self):
        conversation = self.make_direct()

        self.assertEqual(
            conversation.conversation_type,
            Conversation.Type.DIRECT,
        )
        self.assertEqual(
            conversation.memberships.count(),
            2,
        )
        self.assertTrue(
            can_access_conversation(conversation, self.alice)
        )
        self.assertTrue(
            can_access_conversation(conversation, self.bob)
        )

    def test_pending_connection_cannot_start_chat(self):
        self.connect_users(
            self.alice,
            self.bob,
            Connection.Status.PENDING,
        )

        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )

    def test_rejected_connection_cannot_start_chat(self):
        self.connect_users(
            self.alice,
            self.bob,
            Connection.Status.REJECTED,
        )

        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )

    def test_unconnected_users_cannot_start_chat(self):
        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.charlie,
            )

    def test_self_messaging_is_rejected(self):
        with self.assertRaises(ValidationError):
            require_accepted_connection(
                self.alice,
                self.alice,
            )

    def test_direct_conversation_is_reused(self):
        self.connect_users(self.alice, self.bob)

        first, first_created = get_or_create_direct_conversation(
            self.alice,
            self.bob,
        )
        second, second_created = get_or_create_direct_conversation(
            self.bob,
            self.alice,
        )

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.pk, second.pk)

        self.assertEqual(
            Conversation.objects.filter(
                conversation_type=Conversation.Type.DIRECT,
            ).count(),
            1,
        )

    def test_third_party_cannot_access_direct_chat(self):
        conversation = self.make_direct()

        self.assertFalse(
            can_access_conversation(
                conversation,
                self.charlie,
            )
        )

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.charlie,
                "Unauthorized message",
            )

    def test_revoked_connection_blocks_existing_chat(self):
        conversation = self.make_direct()

        connection = Connection.objects.get(
            user_low_id=min(self.alice.pk, self.bob.pk),
            user_high_id=max(self.alice.pk, self.bob.pk),
        )
        connection.status = Connection.Status.REJECTED
        connection.save()

        self.assertFalse(
            can_access_conversation(conversation, self.alice)
        )
        self.assertFalse(
            can_access_conversation(conversation, self.bob)
        )

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.alice,
                "Should not send",
            )

    def test_inactive_user_cannot_start_chat(self):
        self.connect_users(self.alice, self.bob)

        self.bob.is_active = False
        self.bob.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            get_or_create_direct_conversation(
                self.alice,
                self.bob,
            )


class GroupConversationTests(ChatTestBase):

    def test_group_creator_is_owner(self):
        group = self.make_group()

        membership = ConversationMember.objects.get(
            conversation=group,
            user=self.alice,
        )

        self.assertEqual(
            membership.role,
            ConversationMember.Role.OWNER,
        )
        self.assertTrue(
            can_access_conversation(group, self.alice)
        )

    def test_connected_developer_can_be_invited(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob],
        )

        self.assertTrue(
            can_access_conversation(group, self.bob)
        )

    def test_unconnected_developer_cannot_be_invited(self):
        with self.assertRaises(ValidationError):
            self.make_group(
                invited_users=[self.charlie],
            )

        self.assertEqual(
            Conversation.objects.filter(
                conversation_type=Conversation.Type.GROUP,
            ).count(),
            0,
        )

    def test_duplicate_invites_create_one_membership(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob, self.bob],
        )

        self.assertEqual(
            ConversationMember.objects.filter(
                conversation=group,
                user=self.bob,
            ).count(),
            1,
        )

    def test_non_owner_cannot_add_members(self):
        self.connect_users(self.alice, self.bob)
        self.connect_users(self.alice, self.charlie)
        self.connect_users(self.bob, self.charlie)

        group = self.make_group(
            invited_users=[self.bob],
        )

        with self.assertRaises(ValidationError):
            add_group_member(
                group,
                self.bob,
                self.charlie,
            )

    def test_owner_can_add_connected_member(self):
        self.connect_users(self.alice, self.charlie)

        group = self.make_group()

        membership, created = add_group_member(
            group,
            self.alice,
            self.charlie,
        )

        self.assertTrue(created)
        self.assertEqual(
            membership.role,
            ConversationMember.Role.MEMBER,
        )
        self.assertTrue(
            can_access_conversation(group, self.charlie)
        )

    def test_owner_cannot_add_unconnected_member(self):
        group = self.make_group()

        with self.assertRaises(ValidationError):
            add_group_member(
                group,
                self.alice,
                self.david,
            )

    def test_owner_can_remove_member(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob],
        )

        removed = remove_group_member(
            group,
            self.alice,
            self.bob,
        )

        self.assertTrue(removed)
        self.assertFalse(
            can_access_conversation(group, self.bob)
        )

    def test_non_owner_cannot_remove_member(self):
        self.connect_users(self.alice, self.bob)
        self.connect_users(self.alice, self.charlie)

        group = self.make_group(
            invited_users=[self.bob, self.charlie],
        )

        with self.assertRaises(ValidationError):
            remove_group_member(
                group,
                self.bob,
                self.charlie,
            )

    def test_owner_cannot_remove_self(self):
        group = self.make_group()

        with self.assertRaises(ValidationError):
            remove_group_member(
                group,
                self.alice,
                self.alice,
            )

    def test_removed_member_cannot_send_messages(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob],
        )

        remove_group_member(
            group,
            self.alice,
            self.bob,
        )

        with self.assertRaises(ValidationError):
            send_message(
                group,
                self.bob,
                "I should not be allowed.",
            )

    def test_nonmember_cannot_access_group(self):
        group = self.make_group()

        self.assertFalse(
            can_access_conversation(group, self.david)
        )

    def test_group_name_cannot_be_empty(self):
        with self.assertRaises(ValidationError):
            create_group_conversation(
                self.alice,
                "   ",
            )

    def test_group_name_cannot_exceed_limit(self):
        with self.assertRaises(ValidationError):
            create_group_conversation(
                self.alice,
                "A" * 121,
            )

    def test_inactive_user_cannot_create_group(self):
        self.alice.is_active = False
        self.alice.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            create_group_conversation(
                self.alice,
                "Inactive Group",
            )


class MessageSecurityTests(ChatTestBase):

    def test_direct_message_is_saved(self):
        conversation = self.make_direct()

        message = send_message(
            conversation,
            self.alice,
            "Hello Bob!",
        )

        self.assertEqual(message.body, "Hello Bob!")
        self.assertEqual(message.sender, self.alice)
        self.assertEqual(message.conversation, conversation)

    def test_group_member_can_send_message(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob],
        )

        message = send_message(
            group,
            self.bob,
            "Hello team!",
        )

        self.assertEqual(message.body, "Hello team!")

    def test_message_whitespace_is_trimmed(self):
        conversation = self.make_direct()

        message = send_message(
            conversation,
            self.alice,
            "  Hello!  ",
        )

        self.assertEqual(message.body, "Hello!")

    def test_empty_message_is_rejected(self):
        conversation = self.make_direct()

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.alice,
                "   ",
            )

    def test_oversized_message_is_rejected(self):
        conversation = self.make_direct()

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.alice,
                "A" * 5001,
            )

    def test_maximum_length_message_is_allowed(self):
        conversation = self.make_direct()

        message = send_message(
            conversation,
            self.alice,
            "A" * 5000,
        )

        self.assertEqual(len(message.body), 5000)

    def test_nonmember_cannot_create_message_directly(self):
        conversation = self.make_direct()

        with self.assertRaises(ValidationError):
            Message.objects.create(
                conversation=conversation,
                sender=self.charlie,
                body="Unauthorized",
            )

    def test_model_rejects_blank_message(self):
        conversation = self.make_direct()

        with self.assertRaises(ValidationError):
            Message.objects.create(
                conversation=conversation,
                sender=self.alice,
                body="   ",
            )

    def test_inactive_member_cannot_send(self):
        conversation = self.make_direct()

        self.bob.is_active = False
        self.bob.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            send_message(
                conversation,
                self.bob,
                "Should fail",
            )

    def test_group_messages_remain_isolated(self):
        first_group = self.make_group()

        second_group = create_group_conversation(
            self.charlie,
            "Charlie's Group",
        )

        send_message(
            first_group,
            self.alice,
            "Private team message",
        )

        self.assertEqual(
            Message.objects.filter(
                conversation=second_group,
            ).count(),
            0,
        )

        self.assertFalse(
            can_access_conversation(
                first_group,
                self.charlie,
            )
        )

    def test_group_message_rejected_after_removal(self):
        self.connect_users(self.alice, self.bob)

        group = self.make_group(
            invited_users=[self.bob],
        )

        send_message(
            group,
            self.bob,
            "Before removal",
        )

        remove_group_member(
            group,
            self.alice,
            self.bob,
        )

        with self.assertRaises(ValidationError):
            Message.objects.create(
                conversation=group,
                sender=self.bob,
                body="After removal",
            )

        self.assertEqual(
            Message.objects.filter(
                conversation=group,
                sender=self.bob,
            ).count(),
            1,
        )
