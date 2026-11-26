import hashlib
import io
import uuid

from datetime import timedelta
from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.core.files.uploadedfile import (
    SimpleUploadedFile,
)
from django.db import transaction
from django.test import TransactionTestCase
from django.utils import timezone

from community.models import CommunityPost, PostPhoto
from community.photo_uploads import (
    upload_post_photos,
    schedule_unbound_community_cleanup,
)
from media_security.exceptions import (
    MediaStorageError,
    MediaValidationError,
)
from media_security.lifecycle import (
    cleanup_media,
    has_protected_reference,
)
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY, CHAT
from media_security.quotas import storage_usage
from media_security.storage import StoredMedia


class CommunityPhotoUploadTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.author = User.objects.create_user(
            email="upload-author@example.invalid",
        )

        self.other = User.objects.create_user(
            email="upload-other@example.invalid",
        )

        self.post = CommunityPost.objects.create(
            author=self.author,
            content="Community photo upload.",
        )

        self.objects = {}

        self.storage_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage_class = (
            self.storage_patch.start()
        )

        self.addCleanup(
            self.storage_patch.stop
        )

        self.storage = (
            self.storage_class.return_value
        )

        self.storage.upload.side_effect = (
            self.store_object
        )

        self.storage.delete.side_effect = (
            self.delete_object
        )

        self.storage.confirm_deleted.side_effect = (
            lambda key: key not in self.objects
        )

    def photo(self, name="photo.png"):

        buffer = io.BytesIO()

        with Image.new(
            "RGB",
            (32, 32),
            "blue",
        ) as image:

            image.save(
                buffer,
                format="PNG",
            )

        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type="image/png",
        )

    def store_object(
        self,
        media,
        *,
        object_key,
    ):

        self.assertTrue(
            object_key.startswith("community/")
        )

        self.assertEqual(
            media.content_type,
            "image/webp",
        )

        self.assertEqual(
            hashlib.sha256(
                media.content
            ).hexdigest(),
            media.sha256,
        )

        self.objects[object_key] = (
            media.content
        )

        return StoredMedia(
            scope=COMMUNITY,
            key=object_key,
            filename=media.filename,
            content_type=media.content_type,
            size=media.size,
            sha256=media.sha256,
            is_image=media.is_image,
        )

    def delete_object(self, key):

        self.objects.pop(
            key,
            None,
        )

    def upload(self, uploads, **overrides):

        values = {
            "user": self.author,
            "post_id": self.post.pk,
            "uploads": uploads,
        }

        values.update(overrides)

        return upload_post_photos(**values)

    def reservation(
        self,
        *,
        owner=None,
        scope=COMMUNITY,
        state=MediaReservation.State.STORED,
    ):

        return MediaReservation.objects.create(
            owner=owner or self.author,
            scope=scope,
            state=state,
            size=100,
            object_key=(
                scope.lower()
                + "/"
                + uuid.uuid4().hex
                + ".webp"
            ),
        )

    def schedule(self, reservation):

        return schedule_unbound_community_cleanup(
            owner_id=self.author.pk,
            reservation_id=reservation.pk,
        )

    def age(self, reservation):

        MediaReservation.objects.filter(
            pk=reservation.pk,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(minutes=20)
            ),
        )

    def test_single_photo_upload(self):

        result = self.upload([
            self.photo()
        ])

        self.assertEqual(len(result), 1)

        photo = result[0]

        self.assertEqual(
            photo.content_type,
            "image/webp",
        )

        self.assertEqual(
            photo.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertIn(
            photo.reservation.object_key,
            self.objects,
        )

        self.storage_class.assert_called_once_with(
            COMMUNITY
        )

    def test_four_photos_uploaded_in_order(self):

        result = self.upload([
            self.photo(f"photo-{i}.png")
            for i in range(4)
        ])

        self.assertEqual(
            [photo.position for photo in result],
            [1, 2, 3, 4],
        )

        self.assertEqual(
            [photo.filename for photo in result],
            [
                "photo-0.webp",
                "photo-1.webp",
                "photo-2.webp",
                "photo-3.webp",
            ],
        )

        self.assertEqual(len(self.objects), 4)

    def test_invalid_second_file_prevents_all_uploads(self):

        invalid = SimpleUploadedFile(
            "invalid.png",
            b"not an image",
        )

        with self.assertRaises(MediaValidationError):

            self.upload([
                self.photo(),
                invalid,
            ])

        self.storage_class.assert_not_called()

        self.assertEqual(
            MediaReservation.objects.count(),
            0,
        )

    def test_document_rejected(self):

        with self.assertRaises(MediaValidationError):

            self.upload([
                SimpleUploadedFile(
                    "document.txt",
                    b"example text",
                )
            ])

        self.storage_class.assert_not_called()

    def test_oversized_file_rejected(self):

        with self.assertRaises(MediaValidationError):

            self.upload([
                SimpleUploadedFile(
                    "large.png",
                    b"x" * 5000001,
                )
            ])

        self.storage_class.assert_not_called()

    def test_empty_batch_rejected(self):

        with self.assertRaises(ValidationError):

            self.upload([])

        self.storage_class.assert_not_called()

    def test_five_photos_rejected(self):

        with self.assertRaises(ValidationError):

            self.upload([
                self.photo()
                for _ in range(5)
            ])

        self.storage_class.assert_not_called()

    def test_anonymous_user_rejected(self):

        with self.assertRaises(PermissionDenied):

            self.upload(
                [self.photo()],
                user=AnonymousUser(),
            )

        self.storage_class.assert_not_called()

    def test_other_author_rejected(self):

        with self.assertRaises(PermissionDenied):

            self.upload(
                [self.photo()],
                user=self.other,
            )

        self.storage_class.assert_not_called()

    def test_hidden_post_rejected(self):

        CommunityPost.objects.filter(
            pk=self.post.pk,
        ).update(
            status=CommunityPost.Status.HIDDEN,
        )

        with self.assertRaises(PermissionDenied):

            self.upload([self.photo()])

        self.storage_class.assert_not_called()

    def test_restricted_account_rejected(self):

        with patch(
            "community.photo_services.is_feature_restricted",
            return_value=True,
        ):

            with self.assertRaises(PermissionDenied):

                self.upload([self.photo()])

        self.storage_class.assert_not_called()

    def test_inactive_account_rejected(self):

        get_user_model().objects.filter(
            pk=self.author.pk,
        ).update(
            is_active=False,
        )

        with self.assertRaises(PermissionDenied):

            self.upload([self.photo()])

        self.storage_class.assert_not_called()

    def test_existing_four_photos_prevent_upload(self):

        self.upload([
            self.photo()
            for _ in range(4)
        ])

        self.storage_class.reset_mock()

        with self.assertRaises(ValidationError):

            self.upload([self.photo()])

        self.storage_class.assert_not_called()

        self.assertEqual(
            self.post.photos.count(),
            4,
        )

    def test_atomic_context_rejected(self):

        with transaction.atomic():

            with self.assertRaises(MediaStorageError):

                self.upload([self.photo()])

        self.storage_class.assert_not_called()

    def test_partial_remote_failure_preserves_quota(self):

        calls = 0

        def fail_second(media, *, object_key):

            nonlocal calls

            calls += 1

            result = self.store_object(
                media,
                object_key=object_key,
            )

            if calls == 2:

                raise MediaStorageError(
                    "Simulated uncertain upload outcome."
                )

            return result

        self.storage.upload.side_effect = (
            fail_second
        )

        with self.assertRaises(MediaStorageError):

            self.upload([
                self.photo("first.png"),
                self.photo("second.png"),
            ])

        self.assertEqual(
            PostPhoto.objects.count(),
            0,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP,
            ).count(),
            1,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.RESERVED,
            ).count(),
            1,
        )

        self.assertEqual(
            storage_usage(self.author),
            sum(
                len(value)
                for value in self.objects.values()
            ),
        )

        self.storage.delete.assert_not_called()

    def test_binding_failure_schedules_uploaded_batch(self):

        with patch(
            "community.photo_uploads.bind_uploaded_photos",
            side_effect=ValidationError(
                "Simulated binding failure."
            ),
        ):

            with self.assertRaises(ValidationError):

                self.upload([
                    self.photo(),
                    self.photo(),
                ])

        self.assertEqual(
            PostPhoto.objects.count(),
            0,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP,
            ).count(),
            2,
        )

        self.storage.delete.assert_not_called()

    def test_cleanup_scheduling_failure_preserves_original_error(self):

        with patch(
            "community.photo_uploads.bind_uploaded_photos",
            side_effect=ValidationError(
                "Original binding failure."
            ),
        ):

            with patch(
                "community.photo_uploads.schedule_unbound_community_cleanup",
                side_effect=RuntimeError(
                    "Cleanup unavailable."
                ),
            ):

                with self.assertRaisesMessage(
                    ValidationError,
                    "Original binding failure.",
                ):

                    self.upload([self.photo()])

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.STORED,
            ).count(),
            1,
        )

        self.assertGreater(
            storage_usage(self.author),
            0,
        )

    def test_bound_photo_cannot_enter_orphan_cleanup(self):

        photo = self.upload([
            self.photo()
        ])[0]

        self.assertFalse(
            self.schedule(photo.reservation)
        )

        photo.reservation.refresh_from_db()

        self.assertEqual(
            photo.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_other_owner_cleanup_rejected(self):

        reservation = self.reservation(
            owner=self.other,
        )

        self.assertFalse(
            self.schedule(reservation)
        )

    def test_chat_cleanup_rejected(self):

        reservation = self.reservation(
            scope=CHAT,
        )

        self.assertFalse(
            self.schedule(reservation)
        )

    def test_uncertain_reserved_cleanup_rejected(self):

        reservation = self.reservation(
            state=MediaReservation.State.RESERVED,
        )

        self.assertFalse(
            self.schedule(reservation)
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RESERVED,
        )

    def test_unbound_stored_photo_enters_cleanup(self):

        reservation = self.reservation()

        self.assertTrue(
            self.schedule(reservation)
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(self.author),
            100,
        )

    def test_bound_community_reference_is_protected(self):

        photo = self.upload([
            self.photo()
        ])[0]

        self.assertTrue(
            has_protected_reference(
                photo.reservation
            )
        )

    def test_unbound_community_reference_is_not_protected(self):

        reservation = self.reservation()

        self.assertFalse(
            has_protected_reference(
                reservation
            )
        )

    def test_cleanup_grace_period_preserved(self):

        reservation = self.reservation(
            state=MediaReservation.State.CLEANUP,
        )

        self.assertFalse(
            cleanup_media(reservation.pk)
        )

        self.storage.delete.assert_not_called()

    def test_confirmed_cleanup_releases_quota(self):

        reservation = self.reservation(
            state=MediaReservation.State.CLEANUP,
        )

        self.objects[
            reservation.object_key
        ] = b"x" * 100

        self.age(reservation)

        self.assertTrue(
            cleanup_media(reservation.pk)
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.RELEASED,
        )

        self.assertEqual(
            storage_usage(self.author),
            0,
        )

        self.assertNotIn(
            reservation.object_key,
            self.objects,
        )

    def test_unconfirmed_deletion_preserves_quota(self):

        reservation = self.reservation(
            state=MediaReservation.State.CLEANUP,
        )

        self.age(reservation)

        self.storage.confirm_deleted.side_effect = None
        self.storage.confirm_deleted.return_value = False

        self.assertFalse(
            cleanup_media(reservation.pk)
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.assertEqual(
            storage_usage(self.author),
            100,
        )

    def test_bound_photo_blocks_physical_cleanup(self):

        photo = self.upload([
            self.photo()
        ])[0]

        MediaReservation.objects.filter(
            pk=photo.reservation_id,
        ).update(
            state=MediaReservation.State.CLEANUP,
        )

        self.age(photo.reservation)

        self.assertFalse(
            cleanup_media(photo.reservation_id)
        )

        self.storage.delete.assert_not_called()

        self.assertIn(
            photo.reservation.object_key,
            self.objects,
        )
