import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    storage_usage,
)
from media_security.validators import validate_upload

from .models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
)
from .services import send_message
from .message_actions import (
    reply_to_message,
    edit_message,
    delete_message_for_everyone,
)


class MessageActionTests(TestCase):

    def setUp(self):

        User = get_user_model()

        def create_user(email):

            identity = {
                User.USERNAME_FIELD: email,
            }

            if User.USERNAME_FIELD != "email":
                identity["email"] = email

            return User.objects.create_user(
                password="Test-Only-Password-123!",
                **identity,
            )

        self.sender = create_user(
            "actions-sender@example.com"
        )

        self.member = create_user(
            "actions-member@example.com"
        )

        self.outsider = create_user(
            "actions-outsider@example.com"
        )

        self.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Message action verification",
            created_by=self.sender,
        )

        ConversationMember.objects.create(
            conversation=self.conversation,
            user=self.sender,
            role=ConversationMember.Role.OWNER,
        )

        ConversationMember.objects.create(
            conversation=self.conversation,
            user=self.member,
        )

        self.original = send_message(
            self.conversation,
            self.sender,
            "Original message",
        )

    def test_reply_to_message(self):

        message, created = reply_to_message(
            self.conversation,
            self.member,
            self.original.pk,
            "Reply message",
        )

        self.assertTrue(created)
        self.assertEqual(
            message.reply_to_id,
            self.original.pk,
        )

    def test_reply_retry_is_idempotent(self):

        identifier = uuid.uuid4()

        first, created = reply_to_message(
            self.conversation,
            self.member,
            self.original.pk,
            "Reply",
            identifier,
        )

        second, created_again = reply_to_message(
            self.conversation,
            self.member,
            self.original.pk,
            "Reply",
            identifier,
        )

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, second.pk)

    def test_reply_retry_rejects_different_content(self):

        identifier = uuid.uuid4()

        reply_to_message(
            self.conversation,
            self.member,
            self.original.pk,
            "Reply",
            identifier,
        )

        with self.assertRaises(ValidationError):

            reply_to_message(
                self.conversation,
                self.member,
                self.original.pk,
                "Different reply",
                identifier,
            )

    def test_outsider_cannot_reply(self):

        with self.assertRaises(ValidationError):

            reply_to_message(
                self.conversation,
                self.outsider,
                self.original.pk,
                "Unauthorized reply",
            )

    def test_cross_conversation_reply_rejected(self):

        other = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Separate conversation",
            created_by=self.sender,
        )

        ConversationMember.objects.create(
            conversation=other,
            user=self.sender,
            role=ConversationMember.Role.OWNER,
        )

        message = send_message(
            other,
            self.sender,
            "Private message",
        )

        with self.assertRaises(ValidationError):

            reply_to_message(
                self.conversation,
                self.sender,
                message.pk,
                "Invalid reply",
            )

    def test_sender_can_edit(self):

        message, changed = edit_message(
            self.conversation,
            self.sender,
            self.original.pk,
            "Updated message",
        )

        self.assertTrue(changed)
        self.assertEqual(
            message.body,
            "Updated message",
        )
        self.assertIsNotNone(message.edited_at)

    def test_identical_edit_is_noop(self):

        message, changed = edit_message(
            self.conversation,
            self.sender,
            self.original.pk,
            "Original message",
        )

        self.assertFalse(changed)
        self.assertIsNone(message.edited_at)

    def test_other_member_cannot_edit(self):

        with self.assertRaises(ValidationError):

            edit_message(
                self.conversation,
                self.member,
                self.original.pk,
                "Unauthorized edit",
            )

    def test_outsider_cannot_edit(self):

        with self.assertRaises(ValidationError):

            edit_message(
                self.conversation,
                self.outsider,
                self.original.pk,
                "Unauthorized edit",
            )

    def test_invalid_edit_body_rejected(self):

        for body in ("", "   ", "a" * 5001, None, 123):

            with self.subTest(body_type=type(body)):

                with self.assertRaises(ValidationError):

                    edit_message(
                        self.conversation,
                        self.sender,
                        self.original.pk,
                        body,
                    )

    def test_sender_can_delete_for_everyone(self):

        message, changed = delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        self.assertTrue(changed)
        self.assertEqual(message.body, "")
        self.assertIsNotNone(message.deleted_at)
        self.assertFalse(message.has_attachment)

        self.assertTrue(
            Message.objects.filter(
                pk=message.pk,
            ).exists()
        )

    def test_other_member_cannot_delete(self):

        with self.assertRaises(ValidationError):

            delete_message_for_everyone(
                self.conversation,
                self.member,
                self.original.pk,
            )

    def test_delete_is_idempotent(self):

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        message, changed = delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        self.assertFalse(changed)
        self.assertIsNotNone(message.deleted_at)

    def test_deleted_message_cannot_be_edited(self):

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        with self.assertRaises(ValidationError):

            edit_message(
                self.conversation,
                self.sender,
                self.original.pk,
                "Restore deleted content",
            )

    def test_deleted_message_cannot_receive_new_reply(self):

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        with self.assertRaises(ValidationError):

            reply_to_message(
                self.conversation,
                self.member,
                self.original.pk,
                "New reply",
            )

    def test_existing_reply_retains_deleted_target(self):

        reply, created = reply_to_message(
            self.conversation,
            self.member,
            self.original.pk,
            "Existing reply",
        )

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.original.pk,
        )

        reply.refresh_from_db()

        self.assertEqual(
            reply.reply_to_id,
            self.original.pk,
        )

        self.assertTrue(
            reply.reply_to.is_deleted
        )

        self.assertEqual(
            reply.reply_to.body,
            "",
        )

    def test_attachment_deletion_retains_storage_quota(self):

        media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"Attachment deletion test",
            ),
            CHAT,
        )

        reservation = reserve_upload(
            self.sender,
            CHAT,
            media,
        )

        mark_stored(reservation.pk)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        message = Message.objects.create(
            conversation=self.conversation,
            sender=self.sender,
            body="",
            has_attachment=True,
        )

        attachment = MessageAttachment.objects.create(
            message=message,
            reservation=reservation,
            filename=media.filename,
            content_type=media.content_type,
            size=media.size,
            sha256=media.sha256,
            is_image=media.is_image,
        )

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            message.pk,
        )

        attachment.refresh_from_db()
        reservation.refresh_from_db()
        message.refresh_from_db()

        self.assertIsNotNone(
            attachment.deleted_at
        )

        self.assertIsNotNone(
            message.deleted_at
        )

        self.assertFalse(
            message.has_attachment
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            media.size,
        )

    def test_removed_member_cannot_edit(self):

        message = send_message(
            self.conversation,
            self.member,
            "Member message",
        )

        ConversationMember.objects.filter(
            conversation=self.conversation,
            user=self.member,
        ).delete()

        with self.assertRaises(ValidationError):

            edit_message(
                self.conversation,
                self.member,
                message.pk,
                "Unauthorized edit",
            )
