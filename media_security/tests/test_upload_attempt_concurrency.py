import uuid

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db import (
    close_old_connections,
    connection,
    connections,
)
from django.test import TransactionTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import (
    claim_upload_attempt,
    store_reserved_media,
)
from media_security.models import MediaReservation


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL row locking.",
)
class UploadAttemptConcurrencyTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="concurrent-upload@example.com",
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

    def concurrent_operations(self, operation):

        barrier = Barrier(2)

        def worker():

            close_old_connections()

            try:

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET statement_timeout = 10000"
                    )

                barrier.wait(timeout=15)

                try:

                    operation()

                    return "accepted"

                except MediaStorageError:

                    return "rejected"

            finally:

                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:

            futures = [
                executor.submit(worker)
                for _ in range(2)
            ]

            return sorted(
                future.result(timeout=30)
                for future in futures
            )

    def test_concurrent_claims_allow_only_one_winner(self):

        results = self.concurrent_operations(
            lambda: claim_upload_attempt(
                self.reservation.pk,
                self.validated,
            )
        )

        self.assertEqual(
            results,
            ["accepted", "rejected"],
        )

        self.reservation.refresh_from_db()

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_concurrent_uploads_reach_storage_only_once(self):

        with patch(
            "media_security.lifecycle.authorize_upload_request"
        ):

            results = self.concurrent_operations(
                lambda: store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )
            )

        self.assertEqual(
            results,
            ["accepted", "rejected"],
        )

        self.storage.upload.assert_called_once()

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_concurrent_failed_uploads_attempt_storage_once(self):

        self.storage.upload.side_effect = MediaStorageError(
            "Simulated interrupted remote upload."
        )

        with patch(
            "media_security.lifecycle.authorize_upload_request"
        ):

            results = self.concurrent_operations(
                lambda: store_reserved_media(
                    self.reservation.pk,
                    self.validated,
                    self.storage,
                )
            )

        self.assertEqual(
            results,
            ["rejected", "rejected"],
        )

        self.storage.upload.assert_called_once()

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

    def test_claim_is_committed_before_remote_upload(self):

        reservation_id = self.reservation.pk

        def read_from_independent_connection():

            close_old_connections()

            try:

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET statement_timeout = 5000"
                    )

                item = MediaReservation.objects.get(
                    pk=reservation_id
                )

                return (
                    item.state,
                    item.upload_attempted_at,
                )

            finally:

                connections.close_all()

        def remote_upload(*args, **kwargs):

            with ThreadPoolExecutor(max_workers=1) as executor:

                state, attempted_at = executor.submit(
                    read_from_independent_connection
                ).result(timeout=10)

            self.assertEqual(
                state,
                MediaReservation.State.RESERVED,
            )

            self.assertIsNotNone(attempted_at)

            return SimpleNamespace(
                key=self.reservation.object_key,
                size=100,
            )

        self.storage.upload.side_effect = remote_upload

        with patch(
            "media_security.lifecycle.authorize_upload_request"
        ):

            store_reserved_media(
                reservation_id,
                self.validated,
                self.storage,
            )

        self.storage.upload.assert_called_once()

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )
