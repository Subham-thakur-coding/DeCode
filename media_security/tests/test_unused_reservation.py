import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase
from django.utils import timezone

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import (
    cancel_unused_reservation,
    claim_upload_attempt,
    store_reserved_media,
    upload_managed_media,
)
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import storage_usage


class UnusedReservationTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="unused-reservation@example.com",
            password=None,
        )

        self.reservation = MediaReservation.objects.create(
            owner=self.owner,
            scope=CHAT,
            state=MediaReservation.State.RESERVED,
            size=100,
            object_key=f"chat/{uuid.uuid4().hex}.txt",
        )

        self.validated = SimpleNamespace(size=100)

        self.storage = Mock()

        self.storage.upload.return_value = SimpleNamespace(
            key=self.reservation.object_key,
            size=100,
        )

    def reject_budget(self):

        return patch(
            "media_security.lifecycle.authorize_upload_request",
            side_effect=MediaStorageError(
                "Simulated request budget rejection."
            ),
        )

    def test_unused_reservation_can_be_cancelled(self):

        self.assertTrue(
            cancel_unused_reservation(self.reservation.pk)
        )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertIsNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(storage_usage(self.owner), 0)

        self.assertTrue(
            MediaReservation.objects.filter(
                pk=self.reservation.pk
            ).exists()
        )

    def test_claimed_reservation_cannot_be_cancelled(self):

        claim_upload_attempt(
            self.reservation.pk,
            self.validated,
        )

        self.assertFalse(
            cancel_unused_reservation(self.reservation.pk)
        )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(storage_usage(self.owner), 100)

    def test_referenced_reservation_cannot_be_cancelled(self):

        with patch(
            "media_security.lifecycle.has_protected_reference",
            return_value=True,
        ):

            self.assertFalse(
                cancel_unused_reservation(self.reservation.pk)
            )

        self.assertEqual(storage_usage(self.owner), 100)

    def test_nonreserved_states_cannot_be_cancelled(self):

        for state in (
            MediaReservation.State.STORED,
            MediaReservation.State.CLEANUP,
            MediaReservation.State.RELEASED,
        ):

            with self.subTest(state=state):

                MediaReservation.objects.filter(
                    pk=self.reservation.pk
                ).update(state=state)

                self.assertFalse(
                    cancel_unused_reservation(
                        self.reservation.pk
                    )
                )

                self.reservation.refresh_from_db()

                self.assertEqual(
                    self.reservation.state,
                    state,
                )

    def test_budget_rejection_releases_unused_quota(self):

        with self.reject_budget():

            with self.assertRaises(MediaStorageError):

                store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertIsNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(storage_usage(self.owner), 0)

        self.storage.upload.assert_not_called()
        self.storage.delete.assert_not_called()
        self.storage.confirm_deleted.assert_not_called()

    def test_budget_rejection_preserves_existing_claim(self):

        claim_upload_attempt(
            self.reservation.pk,
            self.validated,
        )

        self.reservation.refresh_from_db()

        attempted_at = self.reservation.upload_attempted_at

        with self.reject_budget():

            with self.assertRaises(MediaStorageError):

                store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(
            self.reservation.upload_attempted_at,
            attempted_at,
        )

        self.assertEqual(storage_usage(self.owner), 100)

        self.storage.upload.assert_not_called()
        self.storage.delete.assert_not_called()

    def test_managed_upload_budget_rejection_retains_no_new_bytes(self):

        original_usage = storage_usage(self.owner)

        with patch(
            "media_security.lifecycle.R2MediaStorage"
        ) as factory:

            with self.reject_budget():

                with self.assertRaises(MediaStorageError):

                    upload_managed_media(
                        self.owner,
                        CHAT,
                        SimpleUploadedFile(
                            "budget.txt",
                            b"Budget rejection test",
                        ),
                    )

            factory.return_value.upload.assert_not_called()
            factory.return_value.delete.assert_not_called()

        self.assertEqual(
            storage_usage(self.owner),
            original_usage,
        )

        released = MediaReservation.objects.filter(
            owner=self.owner,
            state=MediaReservation.State.RELEASED,
            upload_attempted_at__isnull=True,
        )

        self.assertEqual(released.count(), 1)

    def test_cancelled_reservation_cannot_upload(self):

        self.assertTrue(
            cancel_unused_reservation(self.reservation.pk)
        )

        with patch(
            "media_security.lifecycle.authorize_upload_request"
        ):

            with self.assertRaises(MediaStorageError):

                store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )

        self.storage.upload.assert_not_called()

    def test_cancellation_inside_transaction_is_rejected(self):

        with transaction.atomic():

            with self.assertRaises(MediaStorageError):

                cancel_unused_reservation(
                    self.reservation.pk
                )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_remote_failure_is_not_cancelled(self):

        self.storage.upload.side_effect = MediaStorageError(
            "Simulated uncertain remote outcome."
        )

        with patch(
            "media_security.lifecycle.authorize_upload_request"
        ):

            with self.assertRaises(MediaStorageError):

                store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertFalse(
            cancel_unused_reservation(self.reservation.pk)
        )

        self.assertEqual(storage_usage(self.owner), 100)
