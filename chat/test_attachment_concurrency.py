import uuid

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections
from django.test import TransactionTestCase

from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    storage_usage,
)
from media_security.storage import StoredMedia
from media_security.validators import validate_upload

from .attachment_services import (
    send_attachment_message,
    schedule_unbound_cleanup,
)
from .message_actions import (
    delete_message_for_everyone,
    reply_to_message,
)
from .models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
)
from .services import send_message


@skipUnless(
    connection.vendor == "postgresql",
    "PostgreSQL concurrency verification required.",
)
class AttachmentConcurrencyTests(TransactionTestCase):

    def setUp(self):
        User = get_user_model()

        self.sender = User.objects.create_user(
            email="parallel-sender@example.com",
            password="TestOnlyPassword123!",
        )

        self.member = User.objects.create_user(
            email="parallel-member@example.com",
            password="TestOnlyPassword123!",
        )

        self.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Concurrent attachment verification",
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

        self.assertTrue(
            connection.features.has_select_for_update
        )

    def fake_upload(self, owner, scope, upload):

        validated = validate_upload(upload, scope)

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
        identifier,
        content=b"Concurrent document",
        reply_to_id=None,
    ):

        return send_attachment_message(
            self.conversation,
            self.sender,
            SimpleUploadedFile(
                "notes.txt",
                content,
            ),
            client_message_id=identifier,
            reply_to_id=reply_to_id,
        )

    def run_workers(self, jobs):

        start_barrier = Barrier(len(jobs))

        def worker(job):

            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute(
                        "SET lock_timeout = '10s'"
                    )
                    cursor.execute(
                        "SET statement_timeout = '20s'"
                    )

                start_barrier.wait(timeout=15)

                return job()

            finally:
                connections.close_all()

        with ThreadPoolExecutor(
            max_workers=len(jobs)
        ) as executor:

            futures = [
                executor.submit(worker, job)
                for job in jobs
            ]

            return [
                future.result(timeout=60)
                for future in futures
            ]

    def concurrent_send(self, contents):

        identifier = uuid.uuid4()
        upload_barrier = Barrier(len(contents))

        def synchronized_upload(owner, scope, upload):

            managed = self.fake_upload(
                owner,
                scope,
                upload,
            )

            upload_barrier.wait(timeout=20)

            return managed

        def send(content):

            try:
                message, created = self.send_file(
                    identifier,
                    content,
                )

                return (
                    "accepted",
                    message.pk,
                    created,
                )

            except ValidationError:
                return (
                    "rejected",
                    None,
                    False,
                )

        with patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=synchronized_upload,
        ):

            return self.run_workers([
                lambda content=content: send(content)
                for content in contents
            ])

    def assert_single_retained_attachment(self):

        self.assertEqual(
            Message.objects.count(),
            1,
        )

        self.assertEqual(
            MessageAttachment.objects.count(),
            1,
        )

        attachment = MessageAttachment.objects.get()

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.STORED,
            ).count(),
            1,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP,
            ).count(),
            1,
        )

        self.assertEqual(
            MediaReservation.objects.count(),
            2,
        )

        self.assertEqual(
            storage_usage(),
            sum(
                MediaReservation.objects.values_list(
                    "size",
                    flat=True,
                )
            ),
        )

    def test_simultaneous_identical_uploads(self):

        results = self.concurrent_send([
            b"Same document",
            b"Same document",
        ])

        self.assertEqual(
            [result[0] for result in results],
            ["accepted", "accepted"],
        )

        self.assertEqual(
            results[0][1],
            results[1][1],
        )

        self.assertEqual(
            sum(result[2] for result in results),
            1,
        )

        self.assert_single_retained_attachment()

    def test_simultaneous_conflicting_uploads(self):

        results = self.concurrent_send([
            b"First document",
            b"Different document",
        ])

        self.assertCountEqual(
            [result[0] for result in results],
            ["accepted", "rejected"],
        )

        self.assert_single_retained_attachment()

    def test_concurrent_delete_for_everyone(self):

        with patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        ):

            message, created = self.send_file(
                uuid.uuid4()
            )

        self.assertTrue(created)

        def delete():

            result, changed = delete_message_for_everyone(
                self.conversation,
                self.sender,
                message.pk,
            )

            return changed

        results = self.run_workers([
            delete,
            delete,
        ])

        self.assertCountEqual(
            results,
            [True, False],
        )

        message.refresh_from_db()

        self.assertIsNotNone(message.deleted_at)
        self.assertFalse(message.has_attachment)
        self.assertEqual(message.body, "")

        attachment = message.attachments.get()

        self.assertIsNotNone(
            attachment.deleted_at
        )

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_concurrent_unbound_cleanup(self):

        managed = self.fake_upload(
            self.sender,
            "CHAT",
            SimpleUploadedFile(
                "notes.txt",
                b"Unbound media",
            ),
        )

        def schedule():

            return schedule_unbound_cleanup(
                managed.reservation_id
            )

        results = self.run_workers([
            schedule,
            schedule,
        ])

        self.assertEqual(
            results,
            [True, True],
        )

        reservation = MediaReservation.objects.get(
            pk=managed.reservation_id,
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_bound_attachment_cannot_enter_unbound_cleanup(self):

        with patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        ):

            message, created = self.send_file(
                uuid.uuid4()
            )

        attachment = message.attachments.get()

        def schedule():

            return schedule_unbound_cleanup(
                attachment.reservation_id
            )

        results = self.run_workers([
            schedule,
            schedule,
        ])

        self.assertEqual(
            results,
            [False, False],
        )

        attachment.reservation.refresh_from_db()

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_invalid_attachment_reply_ids(self):

        with patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        ) as mocked_upload:

            for invalid in (
                True,
                False,
                0,
                -1,
                "1",
                1.0,
            ):

                with self.subTest(value=invalid):

                    with self.assertRaises(ValidationError):

                        self.send_file(
                            uuid.uuid4(),
                            reply_to_id=invalid,
                        )

            mocked_upload.assert_not_called()

    def test_invalid_text_reply_ids(self):

        for invalid in (
            True,
            False,
            None,
            0,
            -1,
            "1",
            1.0,
        ):

            with self.subTest(value=invalid):

                with self.assertRaises(ValidationError):

                    reply_to_message(
                        self.conversation,
                        self.sender,
                        invalid,
                        "Reply verification",
                        uuid.uuid4(),
                    )

        self.assertEqual(
            Message.objects.count(),
            0,
        )

    def test_valid_attachment_reply_retry(self):

        original = send_message(
            self.conversation,
            self.member,
            "Please share the document.",
        )

        identifier = uuid.uuid4()

        with patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        ) as mocked_upload:

            first, created = self.send_file(
                identifier,
                reply_to_id=original.pk,
            )

            second, created_again = self.send_file(
                identifier,
                reply_to_id=original.pk,
            )

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, second.pk)

        self.assertEqual(
            first.reply_to_id,
            original.pk,
        )

        mocked_upload.assert_called_once()
