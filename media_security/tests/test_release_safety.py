import uuid

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from media_security.models import MediaReservation
from media_security.quotas import (
    MediaQuotaError,
    release_after_confirmed_deletion,
    storage_usage,
)


class DirectReleaseSafetyTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="release-safety@example.com",
            password="Local-QA-only-123!",
        )

    def make_reservation(self, state):

        return MediaReservation.objects.create(
            owner=self.owner,
            scope="CHAT",
            state=state,
            size=100,
            object_key=f"chat/{uuid.uuid4().hex}.webp",
        )

    def assert_release_rejected(self, state):

        reservation = self.make_reservation(state)

        before = storage_usage(self.owner)

        with self.assertRaises(MediaQuotaError):

            release_after_confirmed_deletion(
                reservation.pk
            )

        reservation.refresh_from_db()

        self.assertEqual(reservation.state, state)

        self.assertEqual(
            storage_usage(self.owner),
            before,
        )

    def test_reserved_quota_cannot_be_released(self):

        self.assert_release_rejected(
            MediaReservation.State.RESERVED
        )

    def test_stored_quota_cannot_be_released(self):

        self.assert_release_rejected(
            MediaReservation.State.STORED
        )

    def test_cleanup_quota_cannot_be_released(self):

        self.assert_release_rejected(
            MediaReservation.State.CLEANUP
        )

    def test_released_record_cannot_use_legacy_helper(self):

        self.assert_release_rejected(
            MediaReservation.State.RELEASED
        )
