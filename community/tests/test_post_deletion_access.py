import io

from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TransactionTestCase

from community.models import (
    CommunityPost,
    PostPhoto,
    PostComment,
    PostLike,
)
from community.post_services import create_community_post
from community.post_deletion import delete_community_post
from community.photo_access import authorize_public_photo

from media_security.models import MediaReservation
from media_security.exceptions import MediaStorageError
from media_security.quotas import storage_usage
from media_security.storage import StoredMedia


class CommunityPostDeletionAccessTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.author = User.objects.create_user(
            email="deletion-author@example.invalid",
            password="TestPassword123!",
        )

        self.other = User.objects.create_user(
            email="deletion-other@example.invalid",
            password="TestPassword123!",
        )

        upload_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.upload_storage = upload_patch.start()

        self.addCleanup(upload_patch.stop)

        self.upload_storage.return_value.upload.side_effect = (
            self.store
        )

        access_patch = patch(
            "community.photo_access.R2MediaStorage"
        )

        self.access_storage = access_patch.start()

        self.addCleanup(access_patch.stop)

        self.access_storage.return_value.signed_image_url.return_value = (
            "https://example.invalid/signed-image"
        )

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

    def photo(self):

        buffer = io.BytesIO()

        with Image.new("RGB", (32, 32), "blue") as image:
            image.save(buffer, format="PNG")

        return SimpleUploadedFile(
            "photo.png",
            buffer.getvalue(),
            content_type="image/png",
        )

    def create(self, count=1, content="Test post"):

        return create_community_post(
            user=self.author,
            content=content,
            uploads=[
                self.photo()
                for _ in range(count)
            ],
        )

    def delete(self, post, user=None):

        return delete_community_post(
            user=self.author if user is None else user,
            post_id=post.pk,
        )

    def test_delete_text_only_post(self):

        post = self.create(count=0)

        post_id = post.pk

        self.assertEqual(
            self.delete(post),
            post_id,
        )

        self.assertFalse(
            CommunityPost.objects.filter(pk=post_id).exists()
        )

    def test_delete_photo_post(self):

        post = self.create()

        reservation = post.photos.get().reservation

        self.delete(post)

        self.assertFalse(CommunityPost.objects.exists())
        self.assertFalse(PostPhoto.objects.exists())

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_delete_photo_only_post(self):

        post = self.create(content="")

        self.delete(post)

        self.assertFalse(CommunityPost.objects.exists())
        self.assertFalse(PostPhoto.objects.exists())

    def test_delete_four_photos(self):

        post = self.create(count=4)

        self.delete(post)

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP
            ).count(),
            4,
        )

    def test_other_author_cannot_delete(self):

        post = self.create()

        with self.assertRaises(PermissionDenied):
            self.delete(post, user=self.other)

        self.assertTrue(
            CommunityPost.objects.filter(pk=post.pk).exists()
        )

        self.assertEqual(post.photos.count(), 1)

    def test_anonymous_cannot_delete(self):

        post = self.create()

        with self.assertRaises(PermissionDenied):
            self.delete(post, user=AnonymousUser())

    def test_hidden_post_cannot_be_deleted_by_author(self):

        post = self.create()

        CommunityPost.objects.filter(pk=post.pk).update(
            status=CommunityPost.Status.HIDDEN
        )

        with self.assertRaises(PermissionDenied):
            self.delete(post)

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_author_cannot_delete(self, restriction):

        restriction.return_value = False

        post = self.create()

        restriction.return_value = True

        with self.assertRaises(PermissionDenied):
            self.delete(post)

    def test_quota_retained_after_deletion(self):

        post = self.create()

        before = storage_usage()

        self.delete(post)

        self.assertEqual(storage_usage(), before)

        self.upload_storage.return_value.delete.assert_not_called()

        self.upload_storage.return_value.confirm_deleted.assert_not_called()

    def test_comments_and_likes_are_deleted(self):

        post = self.create()

        PostComment.objects.create(
            post=post,
            author=self.other,
            content="Comment",
        )

        PostLike.objects.create(
            post=post,
            user=self.other,
        )

        self.delete(post)

        self.assertFalse(PostComment.objects.exists())
        self.assertFalse(PostLike.objects.exists())

    @patch(
        "community.post_deletion.mark_cleanup_required",
        side_effect=RuntimeError("Simulated cleanup failure"),
    )
    def test_cleanup_failure_rolls_back_deletion(self, cleanup):

        post = self.create()

        photo = post.photos.get()

        with self.assertRaises(RuntimeError):
            self.delete(post)

        self.assertTrue(
            CommunityPost.objects.filter(pk=post.pk).exists()
        )

        self.assertTrue(
            PostPhoto.objects.filter(pk=photo.pk).exists()
        )

        photo.reservation.refresh_from_db()

        self.assertEqual(
            photo.reservation.state,
            MediaReservation.State.STORED,
        )

    def test_invalid_reservation_prevents_deletion(self):

        post = self.create()

        photo = post.photos.get()

        MediaReservation.objects.filter(
            pk=photo.reservation_id
        ).update(
            state=MediaReservation.State.CLEANUP
        )

        with self.assertRaises(ValidationError):
            self.delete(post)

        self.assertTrue(
            CommunityPost.objects.filter(pk=post.pk).exists()
        )

    def test_unrelated_post_preserved(self):

        first = self.create()

        second = self.create()

        self.delete(first)

        self.assertTrue(
            CommunityPost.objects.filter(pk=second.pk).exists()
        )

        self.assertEqual(second.photos.count(), 1)

    def test_published_photo_signed_access(self):

        photo = self.create().photos.get()

        result = authorize_public_photo(
            photo_id=photo.pk
        )

        self.assertEqual(result["photo_id"], photo.pk)

        self.assertEqual(result["expires_in"], 60)

        self.assertEqual(
            result["preview_url"],
            "https://example.invalid/signed-image",
        )

        self.access_storage.assert_called_once_with(
            "COMMUNITY"
        )

        self.access_storage.return_value.signed_image_url.assert_called_once_with(
            photo.reservation.object_key
        )

    def test_hidden_post_photo_access_denied(self):

        post = self.create()

        photo_id = post.photos.get().pk

        CommunityPost.objects.filter(pk=post.pk).update(
            status=CommunityPost.Status.HIDDEN
        )

        with self.assertRaises(Http404):
            authorize_public_photo(photo_id=photo_id)

        self.access_storage.assert_not_called()

    def test_deleted_post_photo_access_denied(self):

        post = self.create()

        photo_id = post.photos.get().pk

        self.delete(post)

        with self.assertRaises(Http404):
            authorize_public_photo(photo_id=photo_id)

        self.access_storage.assert_not_called()

    def test_nonstored_photo_access_denied(self):

        photo = self.create().photos.get()

        for state in (
            MediaReservation.State.RESERVED,
            MediaReservation.State.CLEANUP,
            MediaReservation.State.RELEASED,
        ):

            with self.subTest(state=state):

                MediaReservation.objects.filter(
                    pk=photo.reservation_id
                ).update(state=state)

                with self.assertRaises(Http404):
                    authorize_public_photo(photo_id=photo.pk)

        self.access_storage.assert_not_called()

    def test_invalid_photo_ids_rejected(self):

        for value in (
            True, False, None, "1", 0, -1, 2**63
        ):

            with self.subTest(value=value):

                with self.assertRaises(Http404):
                    authorize_public_photo(photo_id=value)

        self.access_storage.assert_not_called()

    def test_missing_photo_access_denied(self):

        with self.assertRaises(Http404):
            authorize_public_photo(photo_id=999999)

        self.access_storage.assert_not_called()

    def test_reservation_owner_mismatch_denied(self):

        photo = self.create().photos.get()

        MediaReservation.objects.filter(
            pk=photo.reservation_id
        ).update(owner=self.other)

        with self.assertRaises(Http404):
            authorize_public_photo(photo_id=photo.pk)

        self.access_storage.assert_not_called()

    def test_reservation_size_mismatch_denied(self):

        photo = self.create().photos.get()

        MediaReservation.objects.filter(
            pk=photo.reservation_id
        ).update(size=photo.size + 1)

        with self.assertRaises(Http404):
            authorize_public_photo(photo_id=photo.pk)

        self.access_storage.assert_not_called()

    def test_storage_failure_does_not_expose_url(self):

        photo = self.create().photos.get()

        self.access_storage.return_value.signed_image_url.side_effect = (
            MediaStorageError("Simulated storage failure")
        )

        with self.assertRaises(MediaStorageError):
            authorize_public_photo(photo_id=photo.pk)
