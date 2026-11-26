from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TestCase

from community.models import CommunityPost
from community.post_services import create_community_post

from media_security.exceptions import MediaStorageError
from media_security.models import MediaReservation


class CommunityPostTransactionSafetyTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.author = get_user_model().objects.create_user(
            email="post-transaction@example.invalid",
            password="TestPassword123!",
        )

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_text_post_inside_transaction(self, storage):

        self.assertTrue(
            transaction.get_connection().in_atomic_block
        )

        post = create_community_post(
            user=self.author,
            content="Text-only transaction test.",
        )

        self.assertTrue(
            CommunityPost.objects.filter(
                pk=post.pk,
            ).exists()
        )

        self.assertEqual(post.photos.count(), 0)

        storage.assert_not_called()

        self.assertFalse(
            MediaReservation.objects.exists()
        )

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_text_post_rolls_back_with_outer_transaction(
        self,
        storage,
    ):

        with self.assertRaises(RuntimeError):

            with transaction.atomic():

                create_community_post(
                    user=self.author,
                    content="Rollback test.",
                )

                raise RuntimeError(
                    "Simulated outer transaction failure."
                )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        storage.assert_not_called()

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_photo_upload_inside_transaction_is_rejected(
        self,
        storage,
    ):

        upload = SimpleUploadedFile(
            "photo.png",
            b"synthetic test input",
            content_type="image/png",
        )

        with self.assertRaises(MediaStorageError):

            create_community_post(
                user=self.author,
                content="Photograph transaction test.",
                uploads=[upload],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertFalse(
            MediaReservation.objects.exists()
        )

        storage.assert_not_called()

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_photo_only_upload_inside_transaction_is_rejected(
        self,
        storage,
    ):

        upload = SimpleUploadedFile(
            "photo.png",
            b"synthetic test input",
            content_type="image/png",
        )

        with self.assertRaises(MediaStorageError):

            create_community_post(
                user=self.author,
                content="",
                uploads=[upload],
            )

        self.assertFalse(
            CommunityPost.objects.exists()
        )

        self.assertFalse(
            MediaReservation.objects.exists()
        )

        storage.assert_not_called()
