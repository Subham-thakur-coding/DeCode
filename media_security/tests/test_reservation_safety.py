import uuid

from django.contrib.auth import get_user_model
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase

from media_security.models import MediaReservation
from media_security.quotas import (
    MediaQuotaError,
    mark_cleanup_required,
)


class ReservationSafetyTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="reservation-safety@example.com",
            password="Local-QA-only-123!",
        )

    def reservation(self, state):

        return MediaReservation.objects.create(
            owner=self.owner,
            scope="CHAT",
            state=state,
            size=100,
            object_key=(
                f"chat/{uuid.uuid4().hex}.webp"
            ),
        )

    def test_reserved_upload_cannot_enter_cleanup(self):

        reservation = self.reservation(
            MediaReservation.State.RESERVED
        )

        with self.assertRaises(MediaQuotaError):

            mark_cleanup_required(reservation.pk)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_stored_upload_can_enter_cleanup(self):

        reservation = self.reservation(
            MediaReservation.State.STORED
        )

        mark_cleanup_required(reservation.pk)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_cleanup_retry_preserves_original_timestamp(self):

        reservation = self.reservation(
            MediaReservation.State.CLEANUP
        )

        original_timestamp = reservation.updated_at

        mark_cleanup_required(reservation.pk)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.updated_at,
            original_timestamp,
        )

    def test_released_upload_cannot_reenter_cleanup(self):

        reservation = self.reservation(
            MediaReservation.State.RELEASED
        )

        with self.assertRaises(MediaQuotaError):

            mark_cleanup_required(reservation.pk)

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RELEASED,
        )

    def test_owner_deletion_preserves_reserved_upload(self):

        reservation = self.reservation(
            MediaReservation.State.RESERVED
        )

        owner_id = self.owner.pk

        with self.assertRaises(ProtectedError):

            self.owner.delete()

        self.assertTrue(
            get_user_model().objects.filter(
                pk=owner_id
            ).exists()
        )

        self.assertTrue(
            MediaReservation.objects.filter(
                pk=reservation.pk,
                owner_id=owner_id,
                state=MediaReservation.State.RESERVED,
            ).exists()
        )

    def test_owner_deletion_preserves_stored_upload(self):

        reservation = self.reservation(
            MediaReservation.State.STORED
        )

        owner_id = self.owner.pk

        with self.assertRaises(ProtectedError):

            self.owner.delete()

        self.assertTrue(
            MediaReservation.objects.filter(
                pk=reservation.pk,
                owner_id=owner_id,
                state=MediaReservation.State.STORED,
            ).exists()
        )

    def test_owner_deletion_preserves_cleanup_upload(self):

        reservation = self.reservation(
            MediaReservation.State.CLEANUP
        )

        owner_id = self.owner.pk

        with self.assertRaises(ProtectedError):

            self.owner.delete()

        self.assertTrue(
            MediaReservation.objects.filter(
                pk=reservation.pk,
                owner_id=owner_id,
                state=MediaReservation.State.CLEANUP,
            ).exists()
        )
