from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, connections
from django.db import transaction
from django.test import TransactionTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import store_reserved_media
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    reserve_upload,
    mark_cleanup_required,
    storage_usage,
)
from media_security.validators import validate_upload
from media_security.quotas import mark_stored


class PostgreSQLUploadOwnershipTests(TransactionTestCase):

    def setUp(self):

        self.assertEqual(
            connection.vendor,
            "postgresql",
            "Real PostgreSQL verification is mandatory.",
        )

        self.assertTrue(
            connection.features.has_select_for_update_nowait
        )

        self.user = get_user_model().objects.create_user(
            email="upload-ownership@example.com",
            password=None,
        )

        self.validated = validate_upload(
            SimpleUploadedFile(
                "ownership.txt",
                b"Upload ownership verification",
            ),
            CHAT,
        )

        self.reservation = reserve_upload(
            self.user,
            CHAT,
            self.validated,
        )

        self.storage = Mock()

        self.storage.upload.return_value = SimpleNamespace(
            key=self.reservation.object_key,
            size=self.validated.size,
        )

    def store(self):

        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SET statement_timeout = '20s'")

            return store_reserved_media(
                self.reservation.pk,
                self.validated,
                self.storage,
            )

        finally:
            connections.close_all()

    def test_active_upload_holds_database_row_lock(self):

        entered = Event()
        release = Event()

        def remote_upload(*args, **kwargs):

            entered.set()

            if not release.wait(timeout=15):
                raise RuntimeError("Test synchronization timeout.")

            return SimpleNamespace(
                key=self.reservation.object_key,
                size=self.validated.size,
            )

        self.storage.upload.side_effect = remote_upload

        with ThreadPoolExecutor(max_workers=1) as executor:

            future = executor.submit(self.store)

            try:

                self.assertTrue(
                    entered.wait(timeout=10)
                )

                with self.assertRaises(DatabaseError) as error:

                    with transaction.atomic():

                        MediaReservation.objects.select_for_update(
                            nowait=True
                        ).get(
                            pk=self.reservation.pk
                        )

                cause = error.exception.__cause__

                sqlstate = (
                    getattr(cause, "sqlstate", None)
                    or getattr(cause, "pgcode", None)
                )

                self.assertEqual(sqlstate, "55P03")

            finally:
                release.set()

            future.result(timeout=25)

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_duplicate_upload_is_rejected(self):

        entered = Event()
        release = Event()
        second_started = Event()

        def remote_upload(*args, **kwargs):

            entered.set()

            if not release.wait(timeout=15):
                raise RuntimeError("Test synchronization timeout.")

            return SimpleNamespace(
                key=self.reservation.object_key,
                size=self.validated.size,
            )

        def second_upload():

            second_started.set()
            return self.store()

        self.storage.upload.side_effect = remote_upload

        with ThreadPoolExecutor(max_workers=2) as executor:

            first = executor.submit(self.store)

            try:

                self.assertTrue(
                    entered.wait(timeout=10)
                )

                second = executor.submit(second_upload)

                self.assertTrue(
                    second_started.wait(timeout=5)
                )

            finally:
                release.set()

            first.result(timeout=25)

            with self.assertRaises(MediaStorageError):
                second.result(timeout=25)

        self.storage.upload.assert_called_once()

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            storage_usage(),
            self.validated.size,
        )

    def test_failed_remote_upload_retains_quota(self):

        self.storage.upload.side_effect = MediaStorageError(
            "Simulated remote timeout."
        )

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
            storage_usage(),
            self.validated.size,
        )

        self.storage.delete.assert_not_called()

    def test_cleanup_state_prevents_remote_upload(self):

        mark_stored(self.reservation.pk)
        mark_cleanup_required(
            self.reservation.pk
        )

        with self.assertRaises(MediaStorageError):

            store_reserved_media(
                self.reservation.pk,
                self.validated,
                self.storage,
            )

        self.storage.upload.assert_not_called()

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            self.validated.size,
        )
