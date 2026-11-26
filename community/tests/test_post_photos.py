import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from community.models import CommunityPost, PostPhoto
from media_security.models import MediaReservation


class CommunityPostPhotoTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        User = get_user_model()

        cls.author = User.objects.create_user(
            email="photo-author@example.invalid",
        )

        cls.other = User.objects.create_user(
            email="photo-other@example.invalid",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Community photograph test.",
        )

    def reservation(self, **overrides):

        values = {
            "owner": self.author,
            "scope": MediaReservation.Scope.COMMUNITY,
            "state": MediaReservation.State.STORED,
            "size": 100,
            "object_key": (
                "community/"
                + uuid.uuid4().hex
                + ".webp"
            ),
        }

        values.update(overrides)

        return MediaReservation.objects.create(
            **values
        )

    def photo(self, reservation=None, **overrides):

        values = {
            "post": self.post,
            "reservation": (
                reservation or self.reservation()
            ),
            "position": 1,
            "filename": "example.webp",
            "content_type": "image/webp",
            "size": 100,
            "sha256": "a" * 64,
        }

        values.update(overrides)

        return PostPhoto.objects.create(**values)

    def test_valid_photo(self):

        photo = self.photo()

        self.assertEqual(
            photo.post_id,
            self.post.pk,
        )

        self.assertEqual(
            self.post.photos.count(),
            1,
        )

    def test_four_photo_positions(self):

        for position in range(1, 5):
            self.photo(position=position)

        self.assertEqual(
            list(
                self.post.photos.values_list(
                    "position",
                    flat=True,
                )
            ),
            [1, 2, 3, 4],
        )

    def test_fifth_position_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(position=5)

    def test_zero_position_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(position=0)

    def test_duplicate_position_rejected(self):

        self.photo()

        with self.assertRaises(ValidationError):
            self.photo()

    def test_duplicate_reservation_rejected(self):

        reservation = self.reservation()

        self.photo(reservation=reservation)

        with self.assertRaises(ValidationError):
            self.photo(
                reservation=reservation,
                position=2,
            )

    def test_other_user_reservation_rejected(self):

        reservation = self.reservation(
            owner=self.other,
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_chat_reservation_rejected(self):

        reservation = self.reservation(
            scope=MediaReservation.Scope.CHAT,
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_reserved_media_rejected(self):

        reservation = self.reservation(
            state=MediaReservation.State.RESERVED,
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_cleanup_media_rejected(self):

        reservation = self.reservation(
            state=MediaReservation.State.CLEANUP,
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_released_media_rejected(self):

        reservation = self.reservation(
            state=MediaReservation.State.RELEASED,
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_size_mismatch_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(size=99)

    def test_zero_size_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(size=0)

    def test_oversized_photo_rejected(self):

        reservation = self.reservation(
            size=5000001,
        )

        with self.assertRaises(ValidationError):
            self.photo(
                reservation=reservation,
                size=5000001,
            )

    def test_invalid_content_type_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(content_type="image/png")

    def test_invalid_hash_rejected(self):

        with self.assertRaises(ValidationError):
            self.photo(sha256="invalid")

    def test_invalid_filename_rejected(self):

        for filename in (
            "../example.webp",
            "example.exe",
            "example.png",
            "",
        ):

            with self.subTest(filename=filename):

                with self.assertRaises(ValidationError):
                    self.photo(filename=filename)

    def test_invalid_storage_key_rejected(self):

        reservation = self.reservation(
            object_key="chat/invalid.webp",
        )

        with self.assertRaises(ValidationError):
            self.photo(reservation=reservation)

    def test_post_deletion_is_protected(self):

        self.photo()

        with self.assertRaises(ProtectedError):
            self.post.delete()

        self.assertTrue(
            CommunityPost.objects.filter(
                pk=self.post.pk,
            ).exists()
        )

    def test_reservation_deletion_is_protected(self):

        photo = self.photo()

        with self.assertRaises(ProtectedError):
            photo.reservation.delete()

    def test_database_position_constraint(self):

        photo = self.photo()

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                PostPhoto.objects.filter(
                    pk=photo.pk,
                ).update(position=5)

    def test_database_size_constraint(self):

        photo = self.photo()

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                PostPhoto.objects.filter(
                    pk=photo.pk,
                ).update(size=5000001)

    def test_database_content_type_constraint(self):

        photo = self.photo()

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                PostPhoto.objects.filter(
                    pk=photo.pk,
                ).update(content_type="image/png")

    def test_existing_text_only_post_preserved(self):

        self.assertEqual(
            self.post.photos.count(),
            0,
        )

        self.assertEqual(
            self.post.content,
            "Community photograph test.",
        )

        self.assertEqual(
            self.post.status,
            CommunityPost.Status.PUBLISHED,
        )
