import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TransactionTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import (
    cancel_unused_reservation,
    claim_upload_attempt,
    store_reserved_media,
)
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import storage_usage


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL row locking.",
)
class UnusedReservationConcurrencyTests(TransactionTestCase):

    def setUp(self):

        self.owner = get_user_model().objects.create_user(
            email="reservation-concurrency@example.com",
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

    def run_worker(self, operation):

        try:

            with connections["default"].cursor() as cursor:

                cursor.execute(
                    "SET lock_timeout = '10s'"
                )

                cursor.execute(
                    "SET statement_timeout = '20s'"
                )

            return operation()

        finally:

            connections.close_all()

    def claim(self):

        try:

            claim_upload_attempt(
                self.reservation.pk,
                self.validated,
            )

            return True

        except MediaStorageError:

            return False

    def cancel(self):

        return cancel_unused_reservation(
            self.reservation.pk
        )

    def test_cancellation_wins_before_claim(self):

        with ThreadPoolExecutor(max_workers=1) as executor:

            self.assertTrue(
                executor.submit(
                    self.run_worker,
                    self.cancel,
                ).result(timeout=25)
            )

            self.assertFalse(
                executor.submit(
                    self.run_worker,
                    self.claim,
                ).result(timeout=25)
            )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertIsNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            storage_usage(self.owner),
            0,
        )

    def test_claim_wins_before_cancellation(self):

        with ThreadPoolExecutor(max_workers=1) as executor:

            self.assertTrue(
                executor.submit(
                    self.run_worker,
                    self.claim,
                ).result(timeout=25)
            )

            self.assertFalse(
                executor.submit(
                    self.run_worker,
                    self.cancel,
                ).result(timeout=25)
            )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            storage_usage(self.owner),
            100,
        )

    def test_concurrent_claim_and_cancel_are_exclusive(self):

        barrier = Barrier(2)

        def concurrent_claim():

            barrier.wait(timeout=10)

            return self.claim()

        def concurrent_cancel():

            barrier.wait(timeout=10)

            return self.cancel()

        with ThreadPoolExecutor(max_workers=2) as executor:

            claim_future = executor.submit(
                self.run_worker,
                concurrent_claim,
            )

            cancel_future = executor.submit(
                self.run_worker,
                concurrent_cancel,
            )

            claimed = claim_future.result(timeout=30)

            cancelled = cancel_future.result(timeout=30)

        self.assertNotEqual(
            claimed,
            cancelled,
        )

        self.reservation.refresh_from_db()

        if claimed:

            self.assertEqual(
                self.reservation.state,
                MediaReservation.State.RESERVED,
            )

            self.assertIsNotNone(
                self.reservation.upload_attempted_at
            )

            self.assertEqual(
                storage_usage(self.owner),
                100,
            )

        else:

            self.assertEqual(
                self.reservation.state,
                MediaReservation.State.RELEASED,
            )

            self.assertIsNone(
                self.reservation.upload_attempted_at
            )

            self.assertEqual(
                storage_usage(self.owner),
                0,
            )

    def test_active_remote_upload_cannot_be_cancelled(self):

        entered = Event()
        release = Event()
        cancel_started = Event()

        def remote_upload(*args, **kwargs):

            entered.set()

            if not release.wait(timeout=15):

                raise RuntimeError(
                    "Test synchronization timeout."
                )

            return SimpleNamespace(
                key=self.reservation.object_key,
                size=100,
            )

        self.storage.upload.side_effect = remote_upload

        def upload():

            return store_reserved_media(
                self.reservation.pk,
                self.validated,
                self.storage,
            )

        def cancel_during_upload():

            cancel_started.set()

            return self.cancel()

        with ThreadPoolExecutor(max_workers=2) as executor:

            upload_future = executor.submit(
                self.run_worker,
                upload,
            )

            try:

                self.assertTrue(
                    entered.wait(timeout=10)
                )

                self.assertEqual(
                    storage_usage(self.owner),
                    100,
                )

                cancel_future = executor.submit(
                    self.run_worker,
                    cancel_during_upload,
                )

                self.assertTrue(
                    cancel_started.wait(timeout=5)
                )

            finally:

                release.set()

            upload_future.result(timeout=25)

            self.assertFalse(
                cancel_future.result(timeout=25)
            )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            storage_usage(self.owner),
            100,
        )

        self.storage.upload.assert_called_once()
        self.storage.delete.assert_not_called()
