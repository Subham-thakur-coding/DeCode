from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TransactionTestCase
from django.utils import timezone

from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    mark_cleanup_required,
    storage_usage,
)
from media_security.recovery import (
    inspect_media_recovery,
    recover_pending_cleanup,
)
from media_security.validators import validate_upload


class MediaRecoveryTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        identity = {
            User.USERNAME_FIELD:
                "mediarecovery@example.com",
        }

        if User.USERNAME_FIELD != "email":
            identity["email"] = (
                "mediarecovery@example.com"
            )

        self.user = User.objects.create_user(
            password="Test-Only-Password-123!",
            **identity,
        )

        self.media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"Recovery verification",
            ),
            CHAT,
        )

    def make_reservation(
        self,
        state,
        age_minutes=30,
    ):

        reservation = reserve_upload(
            self.user,
            CHAT,
            self.media,
        )

        if state == MediaReservation.State.STORED:
            mark_stored(reservation.pk)

        elif state == MediaReservation.State.CLEANUP:
            mark_stored(reservation.pk)
            mark_cleanup_required(reservation.pk)

        MediaReservation.objects.filter(
            pk=reservation.pk,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(minutes=age_minutes)
            )
        )

        reservation.refresh_from_db()

        return reservation

    def test_inspection_reports_stale_reservations(self):

        self.make_reservation(
            MediaReservation.State.RESERVED
        )

        result = inspect_media_recovery()

        self.assertEqual(
            result["stale_reserved"], 1
        )

    def test_default_mode_performs_no_cleanup(self):

        self.make_reservation(
            MediaReservation.State.CLEANUP
        )

        with patch(
            "media_security.recovery.cleanup_media"
        ) as cleanup:

            result = recover_pending_cleanup()

            cleanup.assert_not_called()

        self.assertEqual(result["selected"], 1)
        self.assertFalse(result["executed"])

    def test_reserved_objects_are_excluded(self):

        self.make_reservation(
            MediaReservation.State.RESERVED
        )

        with patch(
            "media_security.recovery.cleanup_media"
        ) as cleanup:

            result = recover_pending_cleanup(
                execute=True
            )

            cleanup.assert_not_called()

        self.assertEqual(result["selected"], 0)

    def test_stored_objects_are_excluded(self):

        self.make_reservation(
            MediaReservation.State.STORED
        )

        with patch(
            "media_security.recovery.cleanup_media"
        ) as cleanup:

            result = recover_pending_cleanup(
                execute=True
            )

            cleanup.assert_not_called()

        self.assertEqual(result["selected"], 0)

    def test_recent_cleanup_is_excluded(self):

        self.make_reservation(
            MediaReservation.State.CLEANUP,
            age_minutes=1,
        )

        result = recover_pending_cleanup()

        self.assertEqual(result["selected"], 0)

    def test_batch_size_is_enforced(self):

        for _ in range(3):
            self.make_reservation(
                MediaReservation.State.CLEANUP
            )

        result = recover_pending_cleanup(
            limit=2
        )

        self.assertEqual(result["selected"], 2)

    def test_invalid_batch_size_rejected(self):

        for value in (0, -1, 101, True, "10"):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    recover_pending_cleanup(
                        limit=value
                    )

    def test_confirmed_cleanup_releases_quota(self):

        reservation = self.make_reservation(
            MediaReservation.State.CLEANUP
        )

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.confirm_deleted.return_value = True

            result = recover_pending_cleanup(
                execute=True
            )

            storage.delete.assert_called_once_with(
                reservation.object_key
            )

        reservation.refresh_from_db()

        self.assertEqual(result["released"], 1)

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertEqual(storage_usage(), 0)

    def test_unconfirmed_cleanup_retains_quota(self):

        reservation = self.make_reservation(
            MediaReservation.State.CLEANUP
        )

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            storage = factory.return_value

            storage.confirm_deleted.return_value = False

            result = recover_pending_cleanup(
                execute=True
            )

        reservation.refresh_from_db()

        self.assertEqual(result["retained"], 1)

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            self.media.size,
        )

    def test_cleanup_exception_retains_reservation(self):

        self.make_reservation(
            MediaReservation.State.CLEANUP
        )

        with patch(
            "media_security.recovery.cleanup_media",
            side_effect=RuntimeError(
                "Simulated cleanup failure"
            ),
        ):

            result = recover_pending_cleanup(
                execute=True
            )

        self.assertEqual(result["retained"], 1)

        self.assertEqual(
            storage_usage(),
            self.media.size,
        )

    def test_management_command_defaults_to_inspection(self):

        self.make_reservation(
            MediaReservation.State.CLEANUP
        )

        output = StringIO()

        with patch(
            "media_security.recovery.cleanup_media"
        ) as cleanup:

            call_command(
                "recover_media_cleanup",
                stdout=output,
            )

            cleanup.assert_not_called()

        self.assertIn(
            "INSPECTION ONLY",
            output.getvalue(),
        )
