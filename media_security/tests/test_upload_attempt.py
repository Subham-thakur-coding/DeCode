import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import (
    claim_upload_attempt,
    store_reserved_media,
)
from media_security.models import MediaReservation
from media_security.quotas import storage_usage


class DurableUploadAttemptTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="durable-upload@example.com",
            password="Local-QA-only-123!",
        )

        self.reservation = MediaReservation.objects.create(
            owner=self.owner,
            scope="CHAT",
            state=MediaReservation.State.RESERVED,
            size=100,
            object_key=f"chat/{uuid.uuid4().hex}.webp",
        )

        self.validated = SimpleNamespace(size=100)

        self.storage = Mock()

        self.storage.upload.return_value = SimpleNamespace(
            key=self.reservation.object_key,
            size=100,
        )

        budget = patch(
            "media_security.lifecycle.authorize_upload_request"
        )

        budget.start()
        self.addCleanup(budget.stop)

    def test_claim_persists_before_remote_upload(self):

        claim_upload_attempt(
            self.reservation.pk,
            self.validated,
        )

        self.reservation.refresh_from_db()

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(storage_usage(self.owner), 100)

    def test_second_claim_is_rejected(self):

        claim_upload_attempt(
            self.reservation.pk,
            self.validated,
        )

        with self.assertRaises(MediaStorageError):

            claim_upload_attempt(
                self.reservation.pk,
                self.validated,
            )

    def test_failed_upload_preserves_durable_claim(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Simulated remote failure")
        )

        with self.assertRaises(MediaStorageError):

            store_reserved_media(
                self.reservation.pk,
                self.validated,
                self.storage,
            )

        self.reservation.refresh_from_db()

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(storage_usage(self.owner), 100)

    def test_failed_upload_cannot_be_retried(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Simulated remote failure")
        )

        for _ in range(2):

            with self.assertRaises(MediaStorageError):

                store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )

        self.storage.upload.assert_called_once()

    def test_successful_upload_retains_attempt_timestamp(self):

        store_reserved_media(
            self.reservation.pk,
            self.validated,
            self.storage,
        )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.storage.upload.assert_called_once()

    def test_invalid_size_does_not_claim_reservation(self):

        with self.assertRaises(MediaStorageError):

            claim_upload_attempt(
                self.reservation.pk,
                SimpleNamespace(size=101),
            )

        self.reservation.refresh_from_db()

        self.assertIsNone(
            self.reservation.upload_attempted_at
        )

    def test_existing_claim_blocks_remote_upload(self):

        claim_upload_attempt(
            self.reservation.pk,
            self.validated,
        )

        with self.assertRaises(MediaStorageError):

            store_reserved_media(
                self.reservation.pk,
                self.validated,
                self.storage,
            )

        self.storage.upload.assert_not_called()
