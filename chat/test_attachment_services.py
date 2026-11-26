import uuid

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase

from media_security.exceptions import (
    MediaStorageError,
    MediaValidationError,
)
from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    storage_usage,
)
from media_security.storage import StoredMedia
from media_security.validators import validate_upload

from .models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
)
from .services import send_message
from .attachment_services import (
    send_attachment_message,
    schedule_unbound_cleanup,
)


class AttachmentServiceTests(TransactionTestCase):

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
            "attachment-sender@example.com"
        )

        self.member = create_user(
            "attachment-member@example.com"
        )

        self.outsider = create_user(
            "attachment-outsider@example.com"
        )

        self.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Attachment verification",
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

        self.upload_patch = patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        )

        self.upload_mock = self.upload_patch.start()

        self.addCleanup(
            self.upload_patch.stop
        )

    def make_file(
        self,
        content=b"Attachment verification",
        name="notes.txt",
    ):

        return SimpleUploadedFile(
            name,
            content,
        )

    def fake_upload(
        self,
        owner,
        scope,
        upload,
    ):

        validated = validate_upload(
            upload,
            scope,
        )

        reservation = reserve_upload(
            owner,
            scope,
            validated,
        )

        mark_stored(reservation.pk)

        return ManagedMedia(
            reservation_id=reservation.pk,
            media=StoredMedia(
                scope=scope,
                key=reservation.object_key,
                filename=validated.filename,
                content_type=validated.content_type,
                size=validated.size,
                sha256=validated.sha256,
                is_image=validated.is_image,
            ),
        )

    def send_file(
        self,
        *,
        upload=None,
        sender=None,
        body="",
        identifier=None,
        reply_to_id=None,
    ):

        return send_attachment_message(
            self.conversation,
            sender or self.sender,
            upload if upload is not None else self.make_file(),
            body=body,
            client_message_id=identifier or uuid.uuid4(),
            reply_to_id=reply_to_id,
        )

    def test_attachment_only_message(self):

        message, created = self.send_file()

        self.assertTrue(created)
        self.assertEqual(message.body, "")
        self.assertTrue(message.has_attachment)

        attachment = message.attachments.get()

        self.assertEqual(
            attachment.filename,
            "notes.txt",
        )

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_attachment_with_caption(self):

        message, created = self.send_file(
            body="  Project document  ",
        )

        self.assertTrue(created)

        self.assertEqual(
            message.body,
            "Project document",
        )

    def test_attachment_reply(self):

        original = send_message(
            self.conversation,
            self.member,
            "Please share the document.",
        )

        message, created = self.send_file(
            reply_to_id=original.pk,
        )

        self.assertTrue(created)

        self.assertEqual(
            message.reply_to_id,
            original.pk,
        )

    def test_retry_does_not_upload_twice(self):

        identifier = uuid.uuid4()

        first, created = self.send_file(
            identifier=identifier,
        )

        second, created_again = self.send_file(
            identifier=identifier,
        )

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, second.pk)

        self.assertEqual(
            self.upload_mock.call_count,
            1,
        )

        self.assertEqual(
            MediaReservation.objects.count(),
            1,
        )

    def test_retry_with_different_file_rejected(self):

        identifier = uuid.uuid4()

        self.send_file(
            identifier=identifier,
        )

        with self.assertRaises(ValidationError):

            self.send_file(
                identifier=identifier,
                upload=self.make_file(
                    b"Different content"
                ),
            )

        self.assertEqual(
            self.upload_mock.call_count,
            1,
        )

    def test_retry_with_different_caption_rejected(self):

        identifier = uuid.uuid4()

        self.send_file(
            identifier=identifier,
            body="Original caption",
        )

        with self.assertRaises(ValidationError):

            self.send_file(
                identifier=identifier,
                body="Different caption",
            )

        self.assertEqual(
            self.upload_mock.call_count,
            1,
        )

    def test_outsider_rejected_before_upload(self):

        with self.assertRaises(ValidationError):

            self.send_file(
                sender=self.outsider,
            )

        self.upload_mock.assert_not_called()

        self.assertEqual(
            MediaReservation.objects.count(),
            0,
        )

    def test_missing_client_message_id_rejected(self):

        with self.assertRaises(ValidationError):

            send_attachment_message(
                self.conversation,
                self.sender,
                self.make_file(),
            )

        self.upload_mock.assert_not_called()

    def test_invalid_caption_rejected(self):

        for body in (None, 123, "x" * 5001):

            with self.subTest(body_type=type(body)):

                with self.assertRaises(ValidationError):

                    self.send_file(
                        body=body,
                    )

        self.upload_mock.assert_not_called()

    def test_oversized_file_rejected(self):

        with self.assertRaises(MediaValidationError):

            self.send_file(
                upload=self.make_file(
                    b"x" * 5_000_001
                ),
            )

        self.upload_mock.assert_not_called()

    def test_unsupported_file_rejected(self):

        with self.assertRaises(MediaValidationError):

            self.send_file(
                upload=self.make_file(
                    b"Unsupported file",
                    name="program.exe",
                ),
            )

        self.upload_mock.assert_not_called()

    def test_cross_conversation_reply_rejected(self):

        other = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Other conversation",
            created_by=self.sender,
        )

        ConversationMember.objects.create(
            conversation=other,
            user=self.sender,
            role=ConversationMember.Role.OWNER,
        )

        original = send_message(
            other,
            self.sender,
            "Other conversation message",
        )

        with self.assertRaises(ValidationError):

            self.send_file(
                reply_to_id=original.pk,
            )

        self.upload_mock.assert_not_called()

    def test_storage_failure_creates_no_message(self):

        self.upload_mock.side_effect = MediaStorageError(
            "Simulated storage failure"
        )

        with self.assertRaises(MediaStorageError):

            self.send_file()

        self.assertEqual(
            Message.objects.count(),
            0,
        )

        self.assertEqual(
            MessageAttachment.objects.count(),
            0,
        )

    def test_permission_revocation_during_upload(self):

        def upload_then_remove(
            owner,
            scope,
            upload,
        ):

            managed = self.fake_upload(
                owner,
                scope,
                upload,
            )

            ConversationMember.objects.filter(
                conversation=self.conversation,
                user=self.member,
            ).delete()

            return managed

        self.upload_mock.side_effect = upload_then_remove

        with self.assertRaises(ValidationError):

            self.send_file(
                sender=self.member,
            )

        reservation = MediaReservation.objects.get()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            Message.objects.count(),
            0,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_binding_failure_retains_cleanup_quota(self):

        with patch(
            "chat.attachment_services.MessageAttachment.objects.create",
            side_effect=RuntimeError(
                "Simulated attachment binding failure"
            ),
        ):

            with self.assertRaises(RuntimeError):

                self.send_file()

        reservation = MediaReservation.objects.get()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            Message.objects.count(),
            0,
        )

        self.assertEqual(
            MessageAttachment.objects.count(),
            0,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_bound_attachment_protected_from_cleanup(self):

        message, created = self.send_file()

        attachment = message.attachments.get()

        result = schedule_unbound_cleanup(
            attachment.reservation_id,
        )

        self.assertFalse(result)

        attachment.reservation.refresh_from_db()

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_outer_transaction_rejected(self):

        with transaction.atomic():

            with self.assertRaises(MediaStorageError):

                self.send_file()

        self.upload_mock.assert_not_called()

    def test_text_message_id_cannot_be_reused(self):

        identifier = uuid.uuid4()

        from .services import send_message_with_ack

        send_message_with_ack(
            conversation=self.conversation,
            sender=self.sender,
            body="Existing text message",
            client_message_id=identifier,
        )

        with self.assertRaises(ValidationError):

            self.send_file(
                identifier=identifier,
            )

        self.upload_mock.assert_not_called()

    def test_conversation_timestamp_updated(self):

        self.conversation.refresh_from_db()

        previous = self.conversation.updated_at

        self.send_file()

        self.conversation.refresh_from_db()

        self.assertGreater(
            self.conversation.updated_at,
            previous,
        )

    def test_attachment_metadata_matches_reservation(self):

        message, created = self.send_file()

        attachment = message.attachments.get()

        self.assertEqual(
            attachment.reservation.owner_id,
            message.sender_id,
        )

        self.assertEqual(
            attachment.size,
            attachment.reservation.size,
        )

        self.assertEqual(
            attachment.reservation.scope,
            "CHAT",
        )

        self.assertEqual(
            len(attachment.sha256),
            64,
        )
