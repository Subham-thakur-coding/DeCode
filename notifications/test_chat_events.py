import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from chat.models import ConversationMember, Message
from chat.services import (
    add_group_member,
    create_group_conversation,
    get_or_create_direct_conversation,
    remove_group_member,
    send_message_with_ack,
)
from connections.models import Connection
from notifications.models import Notification


User = get_user_model()


class ChatNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="chat-notify-alice@example.com",
            password="TestPassword123!",
        )
        cls.bob = User.objects.create_user(
            email="chat-notify-bob@example.com",
            password="TestPassword123!",
        )
        cls.charlie = User.objects.create_user(
            email="chat-notify-charlie@example.com",
            password="TestPassword123!",
        )
        cls.outsider = User.objects.create_user(
            email="chat-notify-outsider@example.com",
            password="TestPassword123!",
        )

    def connect(self, other):
        return Connection.objects.create(
            sender=self.alice,
            receiver=other,
            status=Connection.Status.ACCEPTED,
        )

    def direct(self):
        self.connect(self.bob)
        conversation, _ = get_or_create_direct_conversation(
            self.alice, self.bob
        )
        return conversation

    def group(self, invited_users=None):
        with self.captureOnCommitCallbacks(execute=True):
            return create_group_conversation(
                creator=self.alice,
                title="DeCode Notification Group",
                invited_users=invited_users,
            )

    def send(self, conversation, sender=None, body="Hello", message_id=None):
        with self.captureOnCommitCallbacks(execute=True):
            return send_message_with_ack(
                conversation=conversation,
                sender=sender or self.alice,
                body=body,
                client_message_id=message_id,
            )

    def test_direct_message_notifies_only_recipient(self):
        conversation = self.direct()
        message, created = self.send(conversation)
        self.assertTrue(created)
        notification = Notification.objects.get(
            notification_type=Notification.Type.DIRECT_MESSAGE
        )
        self.assertEqual(notification.recipient, self.bob)
        self.assertEqual(notification.actor, self.alice)
        self.assertEqual(
            notification.target_url,
            reverse("chat:direct", kwargs={"conversation_id": conversation.pk}),
        )
        self.assertEqual(
            notification.event_key, f"chat:direct:message:{message.pk}"
        )
        self.assertFalse(notification.is_read)
        self.assertFalse(Notification.objects.filter(recipient=self.alice).exists())
        self.assertNotIn(message.body, notification.message)

    def test_direct_reply_notifies_original_sender(self):
        conversation = self.direct()
        self.send(conversation, sender=self.bob)
        notification = Notification.objects.get(
            notification_type=Notification.Type.DIRECT_MESSAGE
        )
        self.assertEqual(notification.recipient, self.alice)
        self.assertEqual(notification.actor, self.bob)

    def test_distinct_direct_messages_create_distinct_notifications(self):
        conversation = self.direct()
        self.send(conversation, message_id=uuid.uuid4())
        self.send(conversation, body="Another message", message_id=uuid.uuid4())
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.bob,
                notification_type=Notification.Type.DIRECT_MESSAGE,
            ).count(), 2
        )

    def test_repeated_message_uuid_does_not_duplicate_notification(self):
        conversation = self.direct()
        client_id = uuid.uuid4()
        first, first_created = self.send(
            conversation, body="Retry-safe", message_id=client_id
        )
        second, second_created = self.send(
            conversation, body="Retry-safe", message_id=client_id
        )
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Message.objects.filter(conversation=conversation).count(), 1)
        self.assertEqual(Notification.objects.count(), 1)

    def test_unauthorized_direct_message_creates_no_notification(self):
        conversation = self.direct()
        with self.assertRaises(ValidationError):
            self.send(conversation, sender=self.outsider)
        self.assertFalse(Notification.objects.exists())

    def test_group_creation_notifies_each_unique_invitee(self):
        self.connect(self.bob)
        self.connect(self.charlie)
        conversation = self.group([self.bob, self.charlie, self.bob])
        notifications = Notification.objects.filter(
            notification_type=Notification.Type.GROUP_INVITATION
        )
        self.assertEqual(notifications.count(), 2)
        self.assertEqual(
            set(notifications.values_list("recipient_id", flat=True)),
            {self.bob.pk, self.charlie.pk},
        )
        self.assertTrue(all(n.actor_id == self.alice.pk for n in notifications))
        self.assertTrue(all(
            n.target_url == reverse(
                "chat:group_detail", kwargs={"conversation_id": conversation.pk}
            ) for n in notifications
        ))
        self.assertFalse(Notification.objects.filter(recipient=self.alice).exists())

    def test_group_creation_without_invitees_creates_no_notifications(self):
        self.group()
        self.assertFalse(Notification.objects.exists())

    def test_adding_member_notifies_new_member_once(self):
        self.connect(self.bob)
        conversation = self.group()
        with self.captureOnCommitCallbacks(execute=True):
            membership, created = add_group_member(
                conversation, self.alice, self.bob
            )
        self.assertTrue(created)
        notification = Notification.objects.get(
            recipient=self.bob,
            notification_type=Notification.Type.GROUP_INVITATION,
        )
        self.assertEqual(notification.actor, self.alice)
        self.assertEqual(
            notification.event_key,
            f"chat:group:member:{membership.pk}:invited",
        )
        with self.captureOnCommitCallbacks(execute=True):
            same_membership, created_again = add_group_member(
                conversation, self.alice, self.bob
            )
        self.assertFalse(created_again)
        self.assertEqual(same_membership.pk, membership.pk)
        self.assertEqual(Notification.objects.count(), 1)

    def test_unauthorized_group_add_creates_no_notification(self):
        self.connect(self.bob)
        self.connect(self.charlie)
        conversation = self.group([self.bob])
        before = Notification.objects.count()
        with self.assertRaises(ValidationError):
            with self.captureOnCommitCallbacks(execute=True):
                add_group_member(conversation, self.bob, self.charlie)
        self.assertEqual(Notification.objects.count(), before)
        self.assertFalse(ConversationMember.objects.filter(
            conversation=conversation, user=self.charlie
        ).exists())

    def test_unconnected_group_invitee_creates_no_notification(self):
        with self.assertRaises(ValidationError):
            self.group([self.outsider])
        self.assertFalse(Notification.objects.exists())

    def test_direct_message_rollback_creates_no_notification(self):
        conversation = self.direct()
        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    send_message_with_ack(
                        conversation, self.alice, "Rollback", uuid.uuid4()
                    )
                    raise RuntimeError("Rollback direct message")
        self.assertFalse(Message.objects.filter(conversation=conversation).exists())
        self.assertFalse(Notification.objects.exists())

    def test_group_invitation_rollback_creates_no_notification(self):
        self.connect(self.bob)
        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    create_group_conversation(
                        self.alice, "Rolled-back group", [self.bob]
                    )
                    raise RuntimeError("Rollback group")
        self.assertFalse(Notification.objects.exists())

    def test_add_group_member_rollback_creates_no_notification(self):
        self.connect(self.bob)
        conversation = self.group()
        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    add_group_member(conversation, self.alice, self.bob)
                    raise RuntimeError("Rollback member addition")
        self.assertFalse(ConversationMember.objects.filter(
            conversation=conversation, user=self.bob
        ).exists())
        self.assertFalse(Notification.objects.exists())

    def test_group_messages_do_not_create_direct_message_notifications(self):
        self.connect(self.bob)
        conversation = self.group([self.bob])
        before = Notification.objects.count()
        self.send(conversation)
        self.assertEqual(Notification.objects.count(), before)
        self.assertFalse(Notification.objects.filter(
            notification_type=Notification.Type.DIRECT_MESSAGE
        ).exists())
