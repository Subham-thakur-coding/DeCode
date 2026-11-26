import io

from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase

from community.models import CommunityPost, PostPhoto
from community.post_services import create_community_post
from community.post_editing import edit_community_post

from media_security.exceptions import (
    MediaStorageError,
    MediaValidationError,
)
from media_security.models import MediaReservation
from media_security.quotas import storage_usage
from media_security.storage import StoredMedia


class CommunityPostEditingTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.author = User.objects.create_user(
            email="post-edit@example.invalid",
            password="TestPassword123!",
        )

        self.other = User.objects.create_user(
            email="other-edit@example.invalid",
            password="TestPassword123!",
        )

        patcher = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage_class = patcher.start()

        self.addCleanup(patcher.stop)

        self.storage = self.storage_class.return_value

        self.storage.upload.side_effect = self.store

        self.post = create_community_post(
            user=self.author,
            content="Original post",
            uploads=[self.photo()],
        )

        self.original = self.post.photos.get()

        self.storage.reset_mock()

    def store(self, media, *, object_key=None):

        return StoredMedia(
            scope="COMMUNITY",
            key=object_key,
            filename=media.filename,
            content_type=media.content_type,
            size=media.size,
            sha256=media.sha256,
            is_image=media.is_image,
        )

    def photo(self, name="photo.png"):

        buffer = io.BytesIO()

        with Image.new("RGB", (32, 32), "blue") as image:
            image.save(buffer, format="PNG")

        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type="image/png",
        )

    def edit(self, **overrides):

        arguments = {
            "user": self.author,
            "post_id": self.post.pk,
            "content": "Updated post",
            "retained_photo_ids": [self.original.pk],
            "expected_updated_at": self.post.updated_at,
            "expected_photo_ids": [self.original.pk],
            "uploads": (),
        }

        arguments.update(overrides)

        return edit_community_post(**arguments)

    def assert_original_unchanged(self):

        self.post.refresh_from_db()

        self.assertEqual(
            self.post.content,
            "Original post",
        )

        self.assertEqual(
            list(
                self.post.photos.values_list(
                    "pk",
                    flat=True,
                )
            ),
            [self.original.pk],
        )

        self.original.reservation.refresh_from_db()

        self.assertEqual(
            self.original.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_edit_text_retains_photo(self):

        result = self.edit()

        self.assertEqual(result.content, "Updated post")
        self.assertEqual(result.photos.count(), 1)

        self.storage.upload.assert_not_called()

    def test_remove_photo_retains_text(self):

        result = self.edit(retained_photo_ids=[])

        self.assertEqual(result.photos.count(), 0)

        self.original.reservation.refresh_from_db()

        self.assertEqual(
            self.original.reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_add_photo(self):

        result = self.edit(
            uploads=[self.photo("new.png")],
        )

        self.assertEqual(result.photos.count(), 2)

        self.assertTrue(
            result.photos.filter(
                pk=self.original.pk
            ).exists()
        )

    def test_replace_photo(self):

        result = self.edit(
            retained_photo_ids=[],
            uploads=[self.photo("replacement.png")],
        )

        self.assertEqual(result.photos.count(), 1)

        self.assertFalse(
            PostPhoto.objects.filter(
                pk=self.original.pk
            ).exists()
        )

        self.original.reservation.refresh_from_db()

        self.assertEqual(
            self.original.reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_convert_to_photo_only(self):

        result = self.edit(content="")

        self.assertEqual(result.content, "")
        self.assertEqual(result.photos.count(), 1)

    def test_replace_photo_only_content(self):

        result = self.edit(
            content="",
            retained_photo_ids=[],
            uploads=[self.photo()],
        )

        self.assertEqual(result.content, "")
        self.assertEqual(result.photos.count(), 1)

    def test_empty_post_rejected(self):

        with self.assertRaises(ValidationError):

            self.edit(
                content=" ",
                retained_photo_ids=[],
            )

        self.assert_original_unchanged()

    def test_four_photos_allowed(self):

        result = self.edit(
            uploads=[
                self.photo(f"new-{i}.png")
                for i in range(3)
            ],
        )

        self.assertEqual(result.photos.count(), 4)

    def test_five_photos_rejected(self):

        with self.assertRaises(ValidationError):

            self.edit(
                uploads=[
                    self.photo(f"new-{i}.png")
                    for i in range(4)
                ],
            )

        self.assert_original_unchanged()

        self.storage.upload.assert_not_called()

    def test_other_author_rejected(self):

        with self.assertRaises(PermissionDenied):
            self.edit(user=self.other)

        self.assert_original_unchanged()

    def test_hidden_post_rejected(self):

        CommunityPost.objects.filter(
            pk=self.post.pk
        ).update(
            status=CommunityPost.Status.HIDDEN
        )

        with self.assertRaises(PermissionDenied):
            self.edit()

        self.storage.upload.assert_not_called()

    def test_inactive_account_rejected(self):

        get_user_model().objects.filter(
            pk=self.author.pk
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.edit()

        self.assert_original_unchanged()

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_account_rejected(self, restriction):

        with self.assertRaises(PermissionDenied):
            self.edit()

        self.assert_original_unchanged()

    def test_duplicate_retained_ids_rejected(self):

        with self.assertRaises(ValidationError):

            self.edit(
                retained_photo_ids=[
                    self.original.pk,
                    self.original.pk,
                ],
            )

        self.assert_original_unchanged()

    def test_foreign_photo_rejected(self):

        other_post = create_community_post(
            user=self.other,
            content="Other post",
            uploads=[self.photo()],
        )

        foreign_photo = other_post.photos.get()

        with self.assertRaises(ValidationError):

            self.edit(
                retained_photo_ids=[foreign_photo.pk],
            )

        self.assert_original_unchanged()

    def test_invalid_identifier_types_rejected(self):

        for value in (True, False, "1", -1, 0, None):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError):

                    self.edit(
                        retained_photo_ids=[value],
                    )

        self.assert_original_unchanged()

    def test_stale_timestamp_rejected(self):

        first = self.edit(content="First edit")

        with self.assertRaises(ValidationError):

            self.edit(content="Stale edit")

        first.refresh_from_db()

        self.assertEqual(first.content, "First edit")

    def test_stale_photo_set_rejected(self):

        with self.assertRaises(ValidationError):

            self.edit(expected_photo_ids=[])

        self.assert_original_unchanged()

    def test_invalid_image_preserves_original(self):

        invalid = SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        )

        with self.assertRaises(MediaValidationError):

            self.edit(
                retained_photo_ids=[],
                uploads=[invalid],
            )

        self.assert_original_unchanged()

        self.storage.upload.assert_not_called()

    def test_upload_failure_preserves_original(self):

        self.storage.upload.side_effect = MediaStorageError(
            "Simulated upload failure"
        )

        with self.assertRaises(MediaStorageError):

            self.edit(
                retained_photo_ids=[],
                uploads=[self.photo()],
            )

        self.assert_original_unchanged()

    @patch(
        "community.post_editing.bind_uploaded_photos",
        side_effect=ValidationError("Simulated binding failure"),
    )
    def test_binding_failure_rolls_back_removal(self, binding):

        with self.assertRaises(ValidationError):

            self.edit(
                retained_photo_ids=[],
                uploads=[self.photo()],
            )

        self.assert_original_unchanged()

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP,
            ).count(),
            1,
        )

    def test_removed_photo_quota_is_retained(self):

        before = storage_usage()

        self.edit(retained_photo_ids=[])

        self.assertEqual(storage_usage(), before)

        self.storage.delete.assert_not_called()

        self.storage.confirm_deleted.assert_not_called()

    def test_oversized_text_rejected(self):

        with self.assertRaises(ValidationError):

            self.edit(content="A" * 5001)

        self.assert_original_unchanged()

    def test_original_visible_during_upload(self):

        def upload(media, *, object_key=None):

            self.assert_original_unchanged()

            return self.store(
                media,
                object_key=object_key,
            )

        self.storage.upload.side_effect = upload

        result = self.edit(
            retained_photo_ids=[],
            uploads=[self.photo()],
        )

        self.assertEqual(result.photos.count(), 1)

    def test_partial_upload_failure_preserves_original(self):

        def upload(media, *, object_key=None):

            if self.storage.upload.call_count == 2:

                raise MediaStorageError(
                    "Simulated second upload failure"
                )

            return self.store(
                media,
                object_key=object_key,
            )

        self.storage.upload.side_effect = upload

        with self.assertRaises(MediaStorageError):

            self.edit(
                retained_photo_ids=[],
                uploads=[self.photo(), self.photo()],
            )

        self.assert_original_unchanged()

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
