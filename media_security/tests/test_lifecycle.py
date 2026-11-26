from media_security.quotas import mark_cleanup_required
from django.utils import timezone
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import (
    upload_managed_media,
    cleanup_media,
)
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import storage_usage
from media_security.storage import StoredMedia


class ManagedMediaTests(TransactionTestCase):

    def setUp(self):
        User = get_user_model()

        identity = {
            User.USERNAME_FIELD:
                "medialifecycle@example.com",
        }

        if User.USERNAME_FIELD != "email":
            identity["email"] = (
                "medialifecycle@example.com"
            )

        self.user = User.objects.create_user(
            password="Test-Only-Password-123!",
            **identity,
        )

        self.storage_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.factory = self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)

        self.storage = self.factory.return_value

        self.storage.confirm_deleted.return_value = True

        def fake_upload(media, *, object_key):
            return StoredMedia(
                scope=CHAT,
                key=object_key,
                filename=media.filename,
                content_type=media.content_type,
                size=media.size,
                sha256=media.sha256,
                is_image=media.is_image,
            )

        self.storage.upload.side_effect = fake_upload

    def upload(self):
        return upload_managed_media(
            self.user,
            CHAT,
            SimpleUploadedFile(
                "notes.txt",
                b"DeCode lifecycle test",
            ),
        )

    def test_successful_managed_upload(self):
        result = self.upload()

        reservation = MediaReservation.objects.get(
            pk=result.reservation_id
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            reservation.object_key,
            result.media.key,
        )

        self.assertEqual(
            storage_usage(),
            result.media.size,
        )

    def test_reserved_key_used_for_upload(self):
        result = self.upload()

        arguments = (
            self.storage.upload.call_args.kwargs
        )

        self.assertEqual(
            arguments["object_key"],
            result.media.key,
        )

    def test_failed_upload_releases_after_cleanup(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Upload failed.")
        )

        with self.assertRaises(MediaStorageError):
            self.upload()

        reservation = MediaReservation.objects.get()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

        self.storage.delete.assert_not_called()
        self.storage.confirm_deleted.assert_not_called()

    def test_failed_cleanup_retains_capacity(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        self.storage.delete.side_effect = (
            MediaStorageError("Deletion failed.")
        )

        self.assertFalse(
            cleanup_media(result.reservation_id)
        )

        reservation = MediaReservation.objects.get(
            pk=result.reservation_id
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

    def test_unconfirmed_deletion_retains_capacity(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        self.storage.confirm_deleted.return_value = False

        self.assertFalse(
            cleanup_media(result.reservation_id)
        )

        self.assertEqual(
            storage_usage(),
            result.media.size,
        )

    def test_confirmed_deletion_releases_capacity(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        self.assertTrue(
            cleanup_media(result.reservation_id)
        )

        self.assertEqual(storage_usage(), 0)

    def test_cleanup_retry(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        self.storage.confirm_deleted.return_value = False

        self.assertFalse(
            cleanup_media(result.reservation_id)
        )

        self.storage.confirm_deleted.return_value = True

        self.assertTrue(
            cleanup_media(result.reservation_id)
        )

        self.assertEqual(storage_usage(), 0)

    def test_released_cleanup_is_idempotent(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        self.assertTrue(
            cleanup_media(result.reservation_id)
        )

        self.storage.delete.reset_mock()

        self.assertTrue(
            cleanup_media(result.reservation_id)
        )

        self.storage.delete.assert_not_called()

    def test_upload_rejected_inside_outer_transaction(self):
        with transaction.atomic():
            with self.assertRaises(MediaStorageError):
                self.upload()

        self.assertEqual(
            MediaReservation.objects.count(),
            0,
        )

    def test_cleanup_rejected_inside_outer_transaction(self):
        result = self.upload()

        with transaction.atomic():
            with self.assertRaises(MediaStorageError):
                cleanup_media(
                    result.reservation_id
                )

        self.storage.delete.assert_not_called()

    def test_storage_unavailable_before_reservation(self):
        self.factory.side_effect = (
            MediaStorageError("Unavailable.")
        )

        with self.assertRaises(MediaStorageError):
            self.upload()

        self.assertEqual(
            MediaReservation.objects.count(),
            0,
        )

    def test_invalid_file_creates_no_reservation(self):
        from media_security.exceptions import (
            MediaValidationError
        )

        with self.assertRaises(MediaValidationError):
            upload_managed_media(
                self.user,
                CHAT,
                SimpleUploadedFile(
                    "program.exe",
                    b"test",
                ),
            )

        self.assertEqual(
            MediaReservation.objects.count(),
            0,
        )

    def test_reservation_exists_before_r2_upload(self):

        from concurrent.futures import ThreadPoolExecutor
        from django.db import connections

        def read_committed_reservation(object_key):

            try:

                db = connections["default"]

                if db.vendor == "postgresql":

                    with db.cursor() as cursor:
                        cursor.execute(
                            "SET statement_timeout = '5s'"
                        )

                reservation = MediaReservation.objects.get(
                    object_key=object_key
                )

                return (
                    reservation.pk,
                    reservation.state,
                    reservation.size,
                    reservation.owner_id,
                    reservation.scope,
                )

            finally:
                connections.close_all()

        def inspect_upload(media, *, object_key):

            reservation = MediaReservation.objects.get(
                object_key=object_key
            )

            self.assertEqual(
                reservation.state,
                MediaReservation.State.RESERVED,
            )

            self.assertTrue(
                transaction.get_connection().in_atomic_block
            )

            with ThreadPoolExecutor(max_workers=1) as executor:

                committed = executor.submit(
                    read_committed_reservation,
                    object_key,
                ).result(timeout=10)

            self.assertEqual(
                committed,
                (
                    reservation.pk,
                    MediaReservation.State.RESERVED,
                    media.size,
                    self.user.pk,
                    CHAT,
                ),
            )

            return StoredMedia(
                scope=CHAT,
                key=object_key,
                filename=media.filename,
                content_type=media.content_type,
                size=media.size,
                sha256=media.sha256,
                is_image=media.is_image,
            )

        self.storage.upload.side_effect = inspect_upload

        result = self.upload()

        reservation = MediaReservation.objects.get(
            pk=result.reservation_id
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            storage_usage(),
            result.media.size,
        )

        self.storage.upload.assert_called_once()


    def prepare_cleanup(self, reservation_id):

        mark_cleanup_required(reservation_id)

        MediaReservation.objects.filter(
            pk=reservation_id,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(minutes=30)
            )
        )


    def test_stored_object_cannot_be_deleted(self):

        result = self.upload()

        self.assertFalse(
            cleanup_media(result.reservation_id)
        )

        reservation = MediaReservation.objects.get(
            pk=result.reservation_id
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        self.storage.delete.assert_not_called()


    def test_recent_cleanup_cannot_be_deleted(self):

        result = self.upload()

        mark_cleanup_required(result.reservation_id)

        self.assertFalse(
            cleanup_media(result.reservation_id)
        )

        self.storage.delete.assert_not_called()

        self.assertEqual(
            storage_usage(),
            result.media.size,
        )


    def test_reserved_object_cannot_be_deleted(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Uncertain upload.")
        )

        with self.assertRaises(MediaStorageError):
            self.upload()

        reservation = MediaReservation.objects.get()

        self.assertFalse(
            cleanup_media(reservation.pk)
        )

        self.storage.delete.assert_not_called()


    def test_protected_reference_blocks_cleanup(self):

        result = self.upload()

        self.prepare_cleanup(result.reservation_id)

        with patch(
            "media_security.lifecycle.has_protected_reference",
            return_value=True,
        ):

            self.assertFalse(
                cleanup_media(result.reservation_id)
            )

        self.storage.delete.assert_not_called()

        self.assertEqual(
            storage_usage(),
            result.media.size,
        )


    def test_unbound_community_cleanup_releases_quota(self):

        import uuid

        result = self.upload()

        reservation = MediaReservation.objects.get(
            pk=result.reservation_id,
        )

        # Preserve the original Chat reservation.
        # Create a separate Community cleanup fixture.
        community = MediaReservation.objects.create(
            owner_id=reservation.owner_id,
            scope=MediaReservation.Scope.COMMUNITY,
            state=MediaReservation.State.STORED,
            size=reservation.size,
            object_key=(
                "community/"
                + uuid.uuid4().hex
                + ".webp"
            ),
        )

        self.prepare_cleanup(community.pk)

        usage_before = storage_usage()

        self.storage.delete.reset_mock()
        self.storage.confirm_deleted.reset_mock()

        self.storage.confirm_deleted.return_value = True

        self.assertTrue(
            cleanup_media(community.pk)
        )

        community.refresh_from_db()
        reservation.refresh_from_db()

        self.assertEqual(
            community.state,
            MediaReservation.State.RELEASED,
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            storage_usage(),
            usage_before - community.size,
        )

        self.storage.delete.assert_called_once_with(
            community.object_key
        )

        self.storage.confirm_deleted.assert_called_once_with(
            community.object_key
        )


    def test_manual_transaction_mode_is_rejected(self):

        with patch(
            "media_security.lifecycle.connection.get_autocommit",
            return_value=False,
        ):

            with self.assertRaises(MediaStorageError):
                self.upload()

        self.storage.upload.assert_not_called()


    def test_uncertain_upload_retains_full_quota(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Remote upload timeout.")
        )

        with self.assertRaises(MediaStorageError):
            self.upload()

        reservation = MediaReservation.objects.get()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(
            storage_usage(),
            reservation.size,
        )

        self.storage.delete.assert_not_called()
