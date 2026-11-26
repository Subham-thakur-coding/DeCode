from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import store_reserved_media
from media_security.models import MediaReservation


class UploadOwnershipTests(SimpleTestCase):

    def setUp(self):

        from unittest.mock import patch as budget_patch

        budget_mock = budget_patch(
            "media_security.lifecycle.authorize_upload_request",
            return_value=None,
        )

        budget_mock.start()
        self.addCleanup(budget_mock.stop)

        self.reservation = MagicMock()
        self.reservation.upload_attempted_at = None
        self.reservation.pk = "reservation"
        self.reservation.scope = "CHAT"
        self.reservation.state = MediaReservation.State.RESERVED
        self.reservation.size = 10
        self.reservation.object_key = "chat/test.txt"

        self.validated = SimpleNamespace(size=10)

        self.storage = MagicMock()

        self.storage.upload.return_value = SimpleNamespace(
            key=self.reservation.object_key,
            size=10,
        )

        self.autocommit = patch(
            "media_security.lifecycle.require_autocommit"
        ).start()

        self.atomic = patch(
            "media_security.lifecycle.transaction.atomic"
        ).start()

        self.query = patch(
            "media_security.lifecycle.MediaReservation.objects"
        ).start()

        self.references = patch(
            "media_security.lifecycle.has_protected_reference",
            return_value=False,
        ).start()

        self.query.select_for_update.return_value.get.return_value = (
            self.reservation
        )

        self.addCleanup(patch.stopall)

    def store(self):

        return store_reserved_media(
            self.reservation.pk,
            self.validated,
            self.storage,
        )

    def test_successful_upload_marks_stored(self):

        result = self.store()

        self.assertEqual(self.query.select_for_update.call_count, 2)
        self.query.select_for_update.assert_called_with()

        self.storage.upload.assert_called_once_with(
            self.validated,
            object_key=self.reservation.object_key,
        )

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(
            self.reservation.save.call_count,
            2,
        )
        self.assertEqual(
            self.reservation.save.call_args_list[0].kwargs,
            {
                "update_fields": [
                    "upload_attempted_at",
                    "updated_at",
                ]
            },
        )
        self.reservation.save.assert_called_with(
            update_fields=["state", "updated_at"]
        )
        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )

        self.assertEqual(
            result.reservation_id,
            self.reservation.pk,
        )

    def test_upload_occurs_inside_transaction(self):

        context = self.atomic.return_value

        def upload(*args, **kwargs):

            self.assertEqual(context.__enter__.call_count, 2)
            self.assertEqual(context.__exit__.call_count, 1)

            self.assertEqual(self.query.select_for_update.call_count, 2)

            return SimpleNamespace(
                key=self.reservation.object_key,
                size=10,
            )

        self.storage.upload.side_effect = upload

        self.store()

        self.assertEqual(context.__exit__.call_count, 2)

    def test_cleanup_reservation_cannot_upload(self):

        self.reservation.state = MediaReservation.State.CLEANUP

        with self.assertRaises(MediaStorageError):
            self.store()

        self.storage.upload.assert_not_called()
        self.reservation.save.assert_not_called()

    def test_released_reservation_cannot_upload(self):

        self.reservation.state = MediaReservation.State.RELEASED

        with self.assertRaises(MediaStorageError):
            self.store()

        self.storage.upload.assert_not_called()

    def test_stored_reservation_cannot_upload_again(self):

        self.reservation.state = MediaReservation.State.STORED

        with self.assertRaises(MediaStorageError):
            self.store()

        self.storage.upload.assert_not_called()

    def test_referenced_reservation_cannot_upload(self):

        self.references.return_value = True

        with self.assertRaises(MediaStorageError):
            self.store()

        self.storage.upload.assert_not_called()

    def test_invalid_reserved_size_rejected(self):

        self.reservation.size = 11

        with self.assertRaises(MediaStorageError):
            self.store()

        self.storage.upload.assert_not_called()

    def test_remote_failure_preserves_reservation(self):

        self.storage.upload.side_effect = MediaStorageError(
            "Simulated remote failure."
        )

        with self.assertRaises(MediaStorageError):
            self.store()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.reservation.save.assert_called_once_with(
            update_fields=[
                "upload_attempted_at",
                "updated_at",
            ]
        )
        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )
        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )
        self.storage.delete.assert_not_called()

    def test_wrong_remote_key_preserves_reservation(self):

        self.storage.upload.return_value.key = "unexpected"

        with self.assertRaises(MediaStorageError):
            self.store()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.reservation.save.assert_called_once_with(
            update_fields=[
                "upload_attempted_at",
                "updated_at",
            ]
        )
        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )
        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_wrong_remote_size_preserves_reservation(self):

        self.storage.upload.return_value.size = 11

        with self.assertRaises(MediaStorageError):
            self.store()

        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )

        self.reservation.save.assert_called_once_with(
            update_fields=[
                "upload_attempted_at",
                "updated_at",
            ]
        )
        self.assertIsNotNone(
            self.reservation.upload_attempted_at
        )
        self.assertEqual(
            self.reservation.state,
            MediaReservation.State.RESERVED,
        )
