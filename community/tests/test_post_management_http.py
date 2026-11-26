import io

from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TransactionTestCase
from django.urls import reverse

from community.models import CommunityPost, PostPhoto
from community.post_services import create_community_post

from media_security.exceptions import MediaStorageError
from media_security.models import MediaReservation
from media_security.storage import StoredMedia


class CommunityPostManagementHTTPTests(TransactionTestCase):

    def setUp(self):

        User = get_user_model()

        self.author = User.objects.create_user(
            email="management-http@example.invalid",
            password="TestPassword123!",
        )

        self.other = User.objects.create_user(
            email="management-other@example.invalid",
            password="TestPassword123!",
        )

        self.client.force_login(self.author)

        patcher = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage = patcher.start()

        self.addCleanup(patcher.stop)

        self.storage.return_value.upload.side_effect = (
            self.store
        )

        preview_patcher = patch(
            "community.photo_access.R2MediaStorage"
        )

        self.preview_storage = preview_patcher.start()

        self.addCleanup(preview_patcher.stop)

        self.preview_storage.return_value.signed_image_url.return_value = (
            "https://example.invalid/signed-image"
        )

        self.post = create_community_post(
            user=self.author,
            content="Original post",
            uploads=[self.photo()],
        )

        self.original = self.post.photos.get()

        self.edit_url = reverse(
            "community:edit",
            args=[self.post.pk],
        )

        self.delete_url = reverse(
            "community:delete",
            args=[self.post.pk],
        )

        self.preview_url = reverse(
            "community:photo_preview",
            args=[self.original.pk],
        )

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

        data = {
            "content": "Updated post",
            "media_edit": "1",
            "edit_revision": self.post.updated_at.isoformat(),
            "expected_photo_ids": [self.original.pk],
            "retained_photo_ids": [self.original.pk],
        }

        data.update(overrides)

        return self.client.post(self.edit_url, data)

    def assert_original_unchanged(self):

        self.post.refresh_from_db()

        self.assertEqual(
            self.post.content,
            "Original post",
        )

        self.assertEqual(self.post.photos.count(), 1)

        self.assertTrue(
            self.post.photos.filter(
                pk=self.original.pk
            ).exists()
        )

    def test_edit_get_exposes_revision(self):

        response = self.client.get(self.edit_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["edit_revision"],
            self.post.updated_at.isoformat(),
        )

        self.assertEqual(
            response.context["edit_photo_ids"],
            [self.original.pk],
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

    def test_edit_text_retains_photo(self):

        response = self.edit()

        self.assertEqual(response.status_code, 302)

        self.post.refresh_from_db()

        self.assertEqual(
            self.post.content,
            "Updated post",
        )

        self.assertEqual(self.post.photos.count(), 1)

        self.storage.return_value.upload.assert_not_called()

    def test_add_photo(self):

        response = self.edit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.post.photos.count(), 2)

    def test_remove_photo(self):

        response = self.edit(
            retained_photo_ids=[],
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.post.photos.count(), 0)

        self.original.reservation.refresh_from_db()

        self.assertEqual(
            self.original.reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_replace_photo(self):

        response = self.edit(
            retained_photo_ids=[],
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.post.photos.count(), 1)

        self.assertFalse(
            PostPhoto.objects.filter(
                pk=self.original.pk
            ).exists()
        )

    def test_photo_only_edit(self):

        response = self.edit(content="")

        self.assertEqual(response.status_code, 302)

        self.post.refresh_from_db()

        self.assertEqual(self.post.content, "")
        self.assertEqual(self.post.photos.count(), 1)

    def test_empty_edit_rejected(self):

        response = self.edit(
            content="",
            retained_photo_ids=[],
        )

        self.assertEqual(response.status_code, 400)

        self.assert_original_unchanged()

    def test_five_photos_rejected(self):

        response = self.edit(
            photos=[
                self.photo()
                for _ in range(4)
            ],
        )

        self.assertEqual(response.status_code, 400)

        self.assert_original_unchanged()

        self.storage.return_value.upload.assert_not_called()

    def test_missing_revision_rejected(self):

        response = self.edit(edit_revision="")

        self.assertEqual(response.status_code, 400)

        self.assert_original_unchanged()

    def test_stale_revision_rejected(self):

        first = self.edit()

        self.assertEqual(first.status_code, 302)

        second = self.edit(content="Stale edit")

        self.assertEqual(second.status_code, 400)

        self.post.refresh_from_db()

        self.assertEqual(
            self.post.content,
            "Updated post",
        )

    def test_invalid_photo_id_rejected(self):

        response = self.edit(
            retained_photo_ids=["invalid"],
        )

        self.assertEqual(response.status_code, 400)

        self.assert_original_unchanged()

    def test_missing_media_contract_rejected(self):

        response = self.client.post(
            self.edit_url,
            {"content": "Unsafe legacy edit"},
        )

        self.assertEqual(response.status_code, 400)

        self.assert_original_unchanged()

    def test_other_author_cannot_edit(self):

        self.client.force_login(self.other)

        response = self.edit()

        self.assertEqual(response.status_code, 404)

        self.assert_original_unchanged()

    def test_edit_storage_failure_preserves_post(self):

        self.storage.return_value.upload.side_effect = (
            MediaStorageError("Simulated failure")
        )

        response = self.edit(
            retained_photo_ids=[],
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 503)

        self.assert_original_unchanged()

    def test_edit_csrf_required(self):

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.author)

        response = client.post(
            self.edit_url,
            {"content": "Unsafe edit"},
        )

        self.assertEqual(response.status_code, 403)

        self.assert_original_unchanged()

    def test_delete_post_schedules_cleanup(self):

        response = self.client.post(self.delete_url)

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            CommunityPost.objects.filter(
                pk=self.post.pk
            ).exists()
        )

        self.original.reservation.refresh_from_db()

        self.assertEqual(
            self.original.reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.storage.return_value.delete.assert_not_called()

    def test_delete_get_does_not_delete(self):

        response = self.client.get(self.delete_url)

        self.assertEqual(response.status_code, 200)

        self.assert_original_unchanged()

    def test_other_author_cannot_delete(self):

        self.client.force_login(self.other)

        response = self.client.post(self.delete_url)

        self.assertEqual(response.status_code, 404)

        self.assert_original_unchanged()

    def test_delete_csrf_required(self):

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.author)

        response = client.post(self.delete_url)

        self.assertEqual(response.status_code, 403)

        self.assert_original_unchanged()

    def test_public_preview(self):

        self.client.logout()

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["expires_in"],
            60,
        )

        self.assertEqual(
            response.json()["preview_url"],
            "https://example.invalid/signed-image",
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

    def test_hidden_post_preview_denied(self):

        CommunityPost.objects.filter(
            pk=self.post.pk
        ).update(
            status=CommunityPost.Status.HIDDEN
        )

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 404)

        self.assertNotIn(
            "preview_url",
            response.json(),
        )

        self.preview_storage.assert_not_called()

    def test_deleted_post_preview_denied(self):

        self.client.post(self.delete_url)

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 404)

        self.preview_storage.assert_not_called()

    def test_preview_storage_failure(self):

        self.preview_storage.return_value.signed_image_url.side_effect = (
            MediaStorageError("Simulated failure")
        )

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 503)

        self.assertNotIn(
            "preview_url",
            response.json(),
        )

    def test_preview_rejects_post_method(self):

        response = self.client.post(self.preview_url)

        self.assertEqual(response.status_code, 405)

        self.preview_storage.assert_not_called()
