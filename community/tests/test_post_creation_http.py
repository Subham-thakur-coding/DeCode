import io

from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TransactionTestCase
from django.urls import reverse

from community.models import CommunityPost, PostPhoto

from media_security.exceptions import MediaStorageError
from media_security.models import MediaReservation
from media_security.quotas import MediaQuotaError
from media_security.storage import StoredMedia


class CommunityPostCreationHTTPTests(TransactionTestCase):

    def setUp(self):
        self.author = get_user_model().objects.create_user(
            email="community-http@example.invalid",
            password="TestPassword123!",
        )

        self.client.force_login(self.author)

        self.url = reverse("community:create")

        storage_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage_class = storage_patch.start()

        self.addCleanup(storage_patch.stop)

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

        with Image.new("RGB", (32, 32), "blue") as image:
            image.save(buffer, format="PNG")

        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type="image/png",
        )

    def submit(self, content="", photos=()):
        return self.client.post(
            self.url,
            {
                "content": content,
                "photos": list(photos),
            },
        )

    def assert_no_post(self):
        self.assertFalse(CommunityPost.objects.exists())
        self.assertFalse(PostPhoto.objects.exists())

    def test_text_only_post(self):
        response = self.submit("Hello DeCode")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            CommunityPost.objects.get().content,
            "Hello DeCode",
        )

        self.storage_class.assert_not_called()

    def test_text_and_photo(self):
        response = self.submit(
            "Hello DeCode",
            [self.photo()],
        )

        self.assertEqual(response.status_code, 302)

        post = CommunityPost.objects.get()

        self.assertEqual(post.content, "Hello DeCode")
        self.assertEqual(post.photos.count(), 1)

    def test_photo_only_post(self):
        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 302)

        post = CommunityPost.objects.get()

        self.assertEqual(post.content, "")
        self.assertEqual(post.photos.count(), 1)

    def test_four_photos(self):
        response = self.submit(
            photos=[
                self.photo(f"photo-{i}.png")
                for i in range(4)
            ],
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(PostPhoto.objects.count(), 4)

    def test_five_photos_rejected(self):
        response = self.submit(
            photos=[self.photo() for _ in range(5)],
        )

        self.assertEqual(response.status_code, 400)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_empty_post_rejected(self):
        response = self.submit("   ")

        self.assertEqual(response.status_code, 400)
        self.assert_no_post()

    def test_oversized_text_rejected(self):
        response = self.submit(
            "A" * 5001,
            [self.photo()],
        )

        self.assertEqual(response.status_code, 400)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_invalid_photo_rejected(self):
        invalid = SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        )

        response = self.submit(
            photos=[self.photo(), invalid],
        )

        self.assertEqual(response.status_code, 400)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_unexpected_upload_field_rejected(self):
        response = self.client.post(
            self.url,
            {
                "content": "Hello",
                "attachment": self.photo(),
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_anonymous_user_rejected(self):
        self.client.logout()

        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 302)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_get_not_allowed(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 405)
        self.assert_no_post()

    @patch(
        "community.views.community_write_restricted",
        return_value=True,
    )
    def test_restricted_user_rejected(self, restriction):
        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 403)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_service_rechecks_restrictions(self, restriction):
        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 403)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_missing_csrf_token_rejected(self):
        client = Client(enforce_csrf_checks=True)

        client.force_login(self.author)

        response = client.post(
            self.url,
            {
                "content": "Hello",
                "photos": [self.photo()],
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assert_no_post()
        self.storage_class.assert_not_called()

    def test_storage_failure_returns_503(self):
        self.storage.upload.side_effect = MediaStorageError(
            "Simulated storage failure"
        )

        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 503)
        self.assert_no_post()

        self.assertEqual(
            MediaReservation.objects.get().state,
            MediaReservation.State.RESERVED,
        )

    @patch(
        "community.post_services.upload_managed_media",
        side_effect=MediaQuotaError("Simulated quota limit"),
    )
    def test_quota_failure_returns_429(self, upload):
        response = self.submit(
            photos=[self.photo()],
        )

        self.assertEqual(response.status_code, 429)
        self.assert_no_post()

    def test_partial_failure_does_not_publish(self):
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

        response = self.submit(
            photos=[self.photo(), self.photo()],
        )

        self.assertEqual(response.status_code, 503)
        self.assert_no_post()

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.CLEANUP,
            ).count(),
            1,
        )

    def test_client_cannot_override_author(self):
        other = get_user_model().objects.create_user(
            email="other-http@example.invalid",
            password="TestPassword123!",
        )

        response = self.client.post(
            self.url,
            {
                "content": "Hello",
                "author": other.pk,
                "status": "hidden",
                "photos": [self.photo()],
            },
        )

        self.assertEqual(response.status_code, 302)

        post = CommunityPost.objects.get()

        self.assertEqual(post.author_id, self.author.pk)

        self.assertEqual(
            post.status,
            CommunityPost.Status.PUBLISHED,
        )
