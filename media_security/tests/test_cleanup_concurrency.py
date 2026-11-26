import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event, Lock
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone

from chat.models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
)

from chat.message_actions import (
    delete_message_for_everyone,
)

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import cleanup_media
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    mark_cleanup_required,
    storage_usage,
)
from media_security.validators import validate_upload


@skipUnless(
    connection.vendor == "postgresql",
    "PostgreSQL row locking is required.",
)
class PhysicalCleanupConcurrencyTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.user = User.objects.create_user(
            email="physical-cleanup@example.com",
            password="TestOnlyPassword123!",
        )

        self.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Physical cleanup security",
            created_by=self.user,
        )

        ConversationMember.objects.create(
            conversation=self.conversation,
            user=self.user,
            role=ConversationMember.Role.OWNER,
        )

        self.validated = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"Physical cleanup verification",
            ),
            CHAT,
        )

    def make_reservation(self, cleanup=True):

        reservation = reserve_upload(
            self.user,
            CHAT,
            self.validated,
        )

        mark_stored(reservation.pk)

        if cleanup:
            self.age_cleanup(reservation.pk)

        reservation.refresh_from_db()

        return reservation

    def age_cleanup(self, reservation_id):

        mark_cleanup_required(reservation_id)

        MediaReservation.objects.filter(
            pk=reservation_id,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(minutes=30)
            )
        )

    def bind_attachment(self, reservation):

        message = Message.objects.create(
            conversation=self.conversation,
            sender=self.user,
            body="Protected document",
            has_attachment=True,
            client_message_id=uuid.uuid4(),
        )

        attachment = MessageAttachment.objects.create(
            message=message,
            reservation=reservation,
            filename=self.validated.filename,
            content_type=self.validated.content_type,
            size=self.validated.size,
            sha256=self.validated.sha256,
            is_image=self.validated.is_image,
        )

        return message, attachment

    def test_concurrent_cleanup_deletes_only_once(self):

        reservation = self.make_reservation()

        barrier = Barrier(2)
        counter_lock = Lock()
        deletion_started = Event()
        allow_deletion = Event()

        calls = []

        def remote_delete(key):

            with counter_lock:
                calls.append(key)

            deletion_started.set()

            if not allow_deletion.wait(timeout=15):
                raise RuntimeError(
                    "Deletion test timed out."
                )

        def worker():

            close_old_connections()

            try:

                barrier.wait(timeout=10)

                return cleanup_media(
                    reservation.pk
                )

            finally:
                connections.close_all()

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.delete.side_effect = remote_delete
            storage.confirm_deleted.return_value = True

            with ThreadPoolExecutor(
                max_workers=2
            ) as executor:

                first = executor.submit(worker)
                second = executor.submit(worker)

                try:

                    self.assertTrue(
                        deletion_started.wait(
                            timeout=10
                        )
                    )

                finally:
                    allow_deletion.set()

                results = [
                    first.result(timeout=30),
                    second.result(timeout=30),
                ]

            self.assertEqual(
                results,
                [True, True],
            )

            self.assertEqual(
                calls,
                [reservation.object_key],
            )

            storage.confirm_deleted.assert_called_once_with(
                reservation.object_key
            )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertEqual(storage_usage(), 0)

    def test_actual_active_attachment_blocks_cleanup(self):

        reservation = self.make_reservation(
            cleanup=False
        )

        message, attachment = self.bind_attachment(
            reservation
        )

        # Simulate an incorrectly scheduled reservation.
        self.age_cleanup(reservation.pk)

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            self.assertFalse(
                cleanup_media(reservation.pk)
            )

            factory.assert_not_called()

        attachment.refresh_from_db()

        self.assertIsNone(
            attachment.deleted_at
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_deleted_attachment_can_be_cleaned(self):

        reservation = self.make_reservation(
            cleanup=False
        )

        message, attachment = self.bind_attachment(
            reservation
        )

        deleted, changed = delete_message_for_everyone(
            self.conversation,
            self.user,
            message.pk,
        )

        self.assertTrue(changed)

        attachment.refresh_from_db()

        self.assertIsNotNone(
            attachment.deleted_at
        )

        self.age_cleanup(reservation.pk)

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.confirm_deleted.return_value = True

            self.assertTrue(
                cleanup_media(reservation.pk)
            )

            storage.delete.assert_called_once_with(
                reservation.object_key
            )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertEqual(storage_usage(), 0)

    def test_failed_remote_delete_retains_reservation(self):

        reservation = self.make_reservation()

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.delete.side_effect = MediaStorageError(
                "Simulated remote deletion failure."
            )

            self.assertFalse(
                cleanup_media(reservation.pk)
            )

            storage.confirm_deleted.assert_not_called()

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_failed_confirmation_retains_reservation(self):

        reservation = self.make_reservation()

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.confirm_deleted.side_effect = (
                MediaStorageError(
                    "Simulated confirmation failure."
                )
            )

            self.assertFalse(
                cleanup_media(reservation.pk)
            )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_cleanup_does_not_release_other_objects(self):

        first = self.make_reservation()

        second = self.make_reservation(
            cleanup=False
        )

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.confirm_deleted.return_value = True

            self.assertTrue(
                cleanup_media(first.pk)
            )

            storage.delete.assert_called_once_with(
                first.object_key
            )

        second.refresh_from_db()

        self.assertEqual(
            second.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            storage_usage(),
            second.size,
        )
