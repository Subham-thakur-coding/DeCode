import uuid

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase
from django.utils import timezone

from media_security.models import MediaReservation
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    storage_usage,
)
from media_security.validators import validate_upload

from .media_recovery import (
    recover_chat_orphans,
    schedule_stale_chat_orphan,
)

from .models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
)


class ChatMediaRecoveryTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.user = User.objects.create_user(
            email="media-recovery@example.com",
            password="TestOnlyPassword123!",
        )

        self.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Media recovery verification",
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
                b"Recovery verification document",
            ),
            "CHAT",
        )

    def create_reservation(
        self,
        *,
        age_hours=25,
        stored=True,
    ):

        reservation = reserve_upload(
            self.user,
            "CHAT",
            self.validated,
        )

        if stored:
            mark_stored(reservation.pk)

        MediaReservation.objects.filter(
            pk=reservation.pk,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(hours=age_hours)
            )
        )

        reservation.refresh_from_db()

        return reservation

    def bind_attachment(self, reservation):

        message = Message.objects.create(
            conversation=self.conversation,
            sender=self.user,
            body="Retained attachment",
            has_attachment=True,
            client_message_id=uuid.uuid4(),
        )

        return MessageAttachment.objects.create(
            message=message,
            reservation=reservation,
            filename=self.validated.filename,
            content_type=self.validated.content_type,
            size=self.validated.size,
            sha256=self.validated.sha256,
            is_image=self.validated.is_image,
        )

    def test_dry_run_does_not_change_state(self):

        reservation = self.create_reservation()

        result = recover_chat_orphans()

        self.assertEqual(result["selected"], 1)
        self.assertEqual(result["scheduled"], 0)
        self.assertFalse(result["executed"])

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

    def test_stale_unbound_object_scheduled(self):

        reservation = self.create_reservation()

        result = recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(result["scheduled"], 1)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_recent_object_preserved(self):

        reservation = self.create_reservation(
            age_hours=1,
        )

        result = recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(result["selected"], 0)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

    def test_bound_attachment_preserved(self):

        reservation = self.create_reservation()

        self.bind_attachment(reservation)

        result = recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(result["selected"], 0)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

    def test_reserved_upload_preserved(self):

        reservation = self.create_reservation(
            stored=False,
        )

        result = recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(result["selected"], 0)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_quota_retained_until_physical_deletion(self):

        reservation = self.create_reservation()

        initial_usage = storage_usage()

        recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(
            storage_usage(),
            initial_usage,
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_repeated_recovery_is_idempotent(self):

        self.create_reservation()

        first = recover_chat_orphans(
            execute=True,
        )

        second = recover_chat_orphans(
            execute=True,
        )

        self.assertEqual(first["scheduled"], 1)
        self.assertEqual(second["scheduled"], 0)

    def test_batch_limit_enforced(self):

        self.create_reservation()
        self.create_reservation()
        self.create_reservation()

        result = recover_chat_orphans(
            limit=2,
            execute=True,
        )

        self.assertEqual(result["selected"], 2)
        self.assertEqual(result["scheduled"], 2)

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.STORED,
            ).count(),
            1,
        )

    def test_invalid_batch_limits(self):

        for invalid in (
            True,
            False,
            0,
            -1,
            101,
            "25",
            1.5,
        ):

            with self.subTest(value=invalid):

                with self.assertRaises(ValueError):
                    recover_chat_orphans(
                        limit=invalid,
                    )

    def test_invalid_execution_flag(self):

        with self.assertRaises(ValueError):
            recover_chat_orphans(
                execute="true",
            )

    def test_attachment_binding_rechecked(self):

        reservation = self.create_reservation()

        self.bind_attachment(reservation)

        cutoff = timezone.now() - timedelta(
            hours=24,
        )

        scheduled = schedule_stale_chat_orphan(
            reservation.pk,
            cutoff,
        )

        self.assertFalse(scheduled)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

    def test_recovery_never_contacts_r2(self):

        self.create_reservation()

        with patch(
            "media_security.storage.R2MediaStorage"
        ) as storage:

            recover_chat_orphans(
                execute=True,
            )

            storage.assert_not_called()
