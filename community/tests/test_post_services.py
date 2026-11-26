import io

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
from django.test import TransactionTestCase

from community.models import CommunityPost, PostPhoto
from community.post_services import (
    create_community_post,
)

from media_security.exceptions import (
    MediaStorageError,
    MediaValidationError,
)
from media_security.models import MediaReservation
from media_security.storage import StoredMedia


class CommunityPostCreationServiceTests(
    TransactionTestCase
):

    def setUp(self):

        self.author = get_user_model().objects.create_user(
            email="post-service@example.invalid",
            password="TestPassword123!",
        )

        self.storage_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage_class = self.storage_patch.start()

        self.addCleanup(self.storage_patch.stop)

        self.storage = self.storage_class.return_value

        self.storage.upload.side_effect = self.store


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

        with Image.new(
            "RGB",
            (32, 32),
            "blue",
        ) as image:

            image.save(buffer, format="PNG")

        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type="image/png",
        )


    def create(self, **overrides):

        arguments = {
            "user": self.author,
            "content": "My development project.",
            "uploads": (),
        }

        arguments.update(overrides)

        return create_community_post(**arguments)


    def test_text_only_post(self):

        post = self.create()

        self.assertEqual(post.author_id, self.author.pk)
        self.assertEqual(post.photos.count(), 0)
        self.storage_class.assert_not_called()


    def test_content_is_trimmed(self):

        post = self.create(content="  Hello DeCode  ")

        self.assertEqual(post.content, "Hello DeCode")


    def test_single_photo(self):

        post = self.create(
            uploads=[self.photo()]
        )

        photo = post.photos.get()

        self.assertEqual(photo.position, 1)
        self.assertEqual(photo.content_type, "image/webp")
        self.assertEqual(
            photo.reservation.state,
            MediaReservation.State.STORED,
        )


    def test_four_photos(self):

        post = self.create(
            uploads=[
                self.photo(f"photo-{i}.png")
                for i in range(4)
            ]
        )

        self.assertEqual(
            list(
                post.photos.values_list(
                    "position",
                    flat=True,
                )
            ),
            [1, 2, 3, 4],
        )


    def test_five_photos_rejected(self):

        with self.assertRaises(ValidationError):

            self.create(
                uploads=[
                    self.photo()
                    for _ in range(5)
                ]
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.storage_class.assert_not_called()


    def test_empty_content_rejected(self):

        with self.assertRaises(ValidationError):

            self.create(content="   ")

        self.assertFalse(
            CommunityPost.objects.exists()
        )


    def test_oversized_content_rejected(self):

        with self.assertRaises(ValidationError):

            self.create(content="A" * 5001)

        self.storage_class.assert_not_called()


    def test_invalid_content_type_rejected(self):

        with self.assertRaises(ValidationError):

            self.create(content=None)


    def test_invalid_upload_collection(self):

        with self.assertRaises(ValidationError):

            self.create(uploads="invalid")


    def test_anonymous_user_rejected(self):

        with self.assertRaises(PermissionDenied):

            self.create(
                user=AnonymousUser(),
                uploads=[self.photo()],
            )

        self.storage_class.assert_not_called()


    def test_inactive_account_rejected(self):

        get_user_model().objects.filter(
            pk=self.author.pk
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):

            self.create(
                uploads=[self.photo()]
            )

        self.storage_class.assert_not_called()


    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_account_rejected(
        self,
        restriction,
    ):

        with self.assertRaises(PermissionDenied):

            self.create(
                uploads=[self.photo()]
            )

        self.storage_class.assert_not_called()


    def test_invalid_batch_never_uploads(self):

        invalid = SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        )

        with self.assertRaises(MediaValidationError):

            self.create(
                uploads=[
                    self.photo(),
                    invalid,
                ]
            )

        self.storage_class.assert_not_called()

        self.assertFalse(
            CommunityPost.objects.exists()
        )


    def test_first_upload_failure_never_publishes(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Simulated upload failure")
        )

        with self.assertRaises(MediaStorageError):

            self.create(
                uploads=[self.photo()]
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.RESERVED,
        )


    def test_partial_upload_failure_schedules_cleanup(self):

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

            self.create(
                uploads=[
                    self.photo("first.png"),
                    self.photo("second.png"),
                ]
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertFalse(
            PostPhoto.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP
            ).count(),
            1,
        )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.RESERVED
            ).count(),
            1,
        )


    @patch(
        "community.post_services.bind_uploaded_photos",
        side_effect=ValidationError("Simulated binding failure"),
    )
    def test_binding_failure_rolls_back_post(
        self,
        binding,
    ):

        with self.assertRaises(ValidationError):

            self.create(
                uploads=[self.photo()]
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertFalse(
            PostPhoto.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.CLEANUP,
        )


    def test_post_not_visible_during_upload(self):

        def upload(media, *, object_key=None):

            self.assertFalse(
                CommunityPost.objects.exists()
            )

            return self.store(
                media,
                object_key=object_key,
            )

        self.storage.upload.side_effect = upload

        post = self.create(
            uploads=[self.photo()]
        )

        self.assertEqual(
            post.status,
            CommunityPost.Status.PUBLISHED,
        )


    def test_no_immediate_remote_deletion(self):

        self.create(
            uploads=[self.photo()]
        )

        self.storage.delete.assert_not_called()
        self.storage.confirm_deleted.assert_not_called()


    def test_photo_only_post(self):

        post = self.create(
            content="",
            uploads=[self.photo()],
        )

        self.assertEqual(post.content, "")
        self.assertEqual(post.photos.count(), 1)
        self.assertEqual(
            post.status,
            CommunityPost.Status.PUBLISHED,
        )

        post.full_clean()

        self.assertFalse(
            hasattr(post, "_creating_with_photos")
        )


    def test_four_photo_only_post(self):

        post = self.create(
            content="",
            uploads=[
                self.photo(f"image-{i}.png")
                for i in range(4)
            ],
        )

        self.assertEqual(post.content, "")
        self.assertEqual(post.photos.count(), 4)


    def test_whitespace_with_photo_is_allowed(self):

        post = self.create(
            content="   ",
            uploads=[self.photo()],
        )

        self.assertEqual(post.content, "")
        self.assertEqual(post.photos.count(), 1)


    def test_empty_model_creation_remains_rejected(self):

        with self.assertRaises(ValidationError):

            CommunityPost.objects.create(
                author=self.author,
                content="",
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )


    def test_existing_photo_only_post_can_be_saved(self):

        post = self.create(
            content="",
            uploads=[self.photo()],
        )

        post.refresh_from_db()
        post.save()

        self.assertEqual(post.content, "")
        self.assertEqual(post.photos.count(), 1)


    def test_text_only_post_cannot_be_emptied(self):

        post = self.create()

        post.content = ""

        with self.assertRaises(ValidationError):
            post.save()

        post.refresh_from_db()

        self.assertEqual(
            post.content,
            "My development project.",
        )


    def test_photo_only_invalid_upload_never_publishes(self):

        invalid = SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        )

        with self.assertRaises(MediaValidationError):

            self.create(
                content="",
                uploads=[invalid],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.storage_class.assert_not_called()


    @patch(
        "community.post_services.bind_uploaded_photos",
        side_effect=ValidationError("Binding failed"),
    )
    def test_photo_only_binding_failure_rolls_back(
        self,
        binding,
    ):

        with self.assertRaises(ValidationError):

            self.create(
                content="",
                uploads=[self.photo()],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertFalse(
            PostPhoto.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.CLEANUP,
        )


    @patch(
        "community.post_services.bind_uploaded_photos",
        return_value=(),
    )
    def test_missing_binding_cannot_publish(
        self,
        binding,
    ):

        with self.assertRaises(ValidationError):

            self.create(
                content="",
                uploads=[self.photo()],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.CLEANUP,
        )


    def test_photo_only_upload_failure_never_publishes(self):

        self.storage.upload.side_effect = (
            MediaStorageError("Simulated upload failure")
        )

        with self.assertRaises(MediaStorageError):

            self.create(
                content="",
                uploads=[self.photo()],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.RESERVED,
        )


    def test_temporary_permission_outside_transaction_rejected(self):

        post = CommunityPost(
            author=self.author,
            content="",
        )

        post._creating_with_photos = True

        with self.assertRaises(ValidationError):
            post.save()

        self.assertFalse(
            CommunityPost.objects.exists()
        )


    def test_photo_only_post_without_reference_fails_validation(self):

        post = self.create(
            content="",
            uploads=[self.photo()],
        )

        # Deliberately simulate an invalid internal state.
        # Production removal must use the managed lifecycle.
        post.photos.all().delete()

        with self.assertRaises(ValidationError):
            post.full_clean()
