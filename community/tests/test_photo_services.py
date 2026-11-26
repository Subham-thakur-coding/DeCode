import uuid

from dataclasses import replace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from community.models import CommunityPost, PostPhoto
from community.photo_services import bind_uploaded_photos
from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY
from media_security.storage import StoredMedia


class CommunityPhotoBindingTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        User = get_user_model()

        cls.author = User.objects.create_user(
            email="binding-author@example.invalid",
        )

        cls.other = User.objects.create_user(
            email="binding-other@example.invalid",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Photo binding test.",
        )

        cls.second_post = CommunityPost.objects.create(
            author=cls.author,
            content="Second photo binding test.",
        )

    def managed(self, owner=None, **overrides):

        values = {
            "owner": owner or self.author,
            "scope": COMMUNITY,
            "state": MediaReservation.State.STORED,
            "size": 100,
            "object_key": (
                "community/" + uuid.uuid4().hex + ".webp"
            ),
        }

        values.update(overrides)

        reservation = MediaReservation.objects.create(
            **values
        )

        return ManagedMedia(
            reservation_id=reservation.pk,
            media=StoredMedia(
                scope=COMMUNITY,
                key=reservation.object_key,
                filename="photo.webp",
                content_type="image/webp",
                size=reservation.size,
                sha256="a" * 64,
                is_image=True,
            ),
        )

    def bind(self, photos, **overrides):

        values = {
            "user": self.author,
            "post_id": self.post.pk,
            "managed_photos": photos,
        }

        values.update(overrides)

        return bind_uploaded_photos(**values)

    def test_single_photo(self):

        managed = self.managed()
        result = self.bind([managed])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].position, 1)
        self.assertEqual(
            result[0].reservation_id,
            managed.reservation_id,
        )

    def test_four_photos_preserve_order(self):

        managed = [self.managed() for _ in range(4)]

        result = self.bind(managed)

        self.assertEqual(
            [photo.position for photo in result],
            [1, 2, 3, 4],
        )

        self.assertEqual(
            [photo.reservation_id for photo in result],
            [item.reservation_id for item in managed],
        )

    def test_incremental_binding(self):

        self.bind([self.managed(), self.managed()])

        result = self.bind([self.managed()])

        self.assertEqual(result[0].position, 3)

    def test_fifth_photo_rejected(self):

        self.bind([self.managed() for _ in range(4)])

        with self.assertRaises(ValidationError):
            self.bind([self.managed()])

        self.assertEqual(self.post.photos.count(), 4)

    def test_oversized_batch_rejected(self):

        with self.assertRaises(ValidationError):
            self.bind([self.managed() for _ in range(5)])

        self.assertEqual(self.post.photos.count(), 0)

    def test_empty_batch_rejected(self):

        with self.assertRaises(ValidationError):
            self.bind([])

    def test_duplicate_reservation_in_batch(self):

        managed = self.managed()

        with self.assertRaises(ValidationError):
            self.bind([managed, managed])

        self.assertEqual(self.post.photos.count(), 0)

    def test_already_bound_reservation_rejected(self):

        managed = self.managed()

        self.bind([managed])

        with self.assertRaises(ValidationError):
            self.bind([managed])

        self.assertEqual(self.post.photos.count(), 1)

    def test_cross_post_reuse_rejected(self):

        managed = self.managed()

        self.bind([managed])

        with self.assertRaises(ValidationError):
            self.bind(
                [managed],
                post_id=self.second_post.pk,
            )

        self.assertEqual(
            self.second_post.photos.count(),
            0,
        )

    def test_anonymous_user_rejected(self):

        with self.assertRaises(PermissionDenied):
            self.bind(
                [self.managed()],
                user=AnonymousUser(),
            )

    def test_other_post_author_rejected(self):

        with self.assertRaises(PermissionDenied):
            self.bind(
                [self.managed(owner=self.other)],
                user=self.other,
            )

    def test_inactive_account_rechecked(self):

        get_user_model().objects.filter(
            pk=self.author.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.bind([self.managed()])

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_account_rejected(self, restriction):

        with self.assertRaises(PermissionDenied):
            self.bind([self.managed()])

        restriction.assert_called()

    def test_hidden_post_rejected(self):

        CommunityPost.objects.filter(
            pk=self.post.pk,
        ).update(
            status=CommunityPost.Status.HIDDEN,
        )

        with self.assertRaises(PermissionDenied):
            self.bind([self.managed()])

    def test_invalid_post_identifiers(self):

        managed = self.managed()

        for value in (True, False, 0, -1, "1", 2**63):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError):
                    self.bind([managed], post_id=value)

    def test_other_users_media_rejected(self):

        with self.assertRaises(PermissionDenied):
            self.bind([
                self.managed(owner=self.other)
            ])

    def test_chat_reservation_rejected(self):

        with self.assertRaises(ValidationError):
            self.bind([
                self.managed(
                    scope=MediaReservation.Scope.CHAT,
                )
            ])

    def test_nonstored_states_rejected(self):

        for state in (
            MediaReservation.State.RESERVED,
            MediaReservation.State.CLEANUP,
            MediaReservation.State.RELEASED,
        ):

            with self.subTest(state=state):

                with self.assertRaises(ValidationError):
                    self.bind([
                        self.managed(state=state)
                    ])

    def test_missing_reservation_rejected(self):

        managed = replace(
            self.managed(),
            reservation_id=uuid.uuid4(),
        )

        with self.assertRaises(ValidationError):
            self.bind([managed])

    def test_size_mismatch_rejected(self):

        managed = self.managed()

        managed = replace(
            managed,
            media=replace(managed.media, size=99),
        )

        with self.assertRaises(ValidationError):
            self.bind([managed])

    def test_key_mismatch_rejected(self):

        managed = self.managed()

        managed = replace(
            managed,
            media=replace(
                managed.media,
                key=(
                    "community/"
                    + uuid.uuid4().hex
                    + ".webp"
                ),
            ),
        )

        with self.assertRaises(ValidationError):
            self.bind([managed])

    def test_invalid_metadata_rejected(self):

        managed = self.managed()

        for changes in (
            {"scope": "CHAT"},
            {"is_image": False},
            {"content_type": "image/png"},
            {"sha256": "invalid"},
            {"filename": "../photo.webp"},
            {"size": True},
            {"size": 5000001},
            {"key": "community/invalid.webp"},
        ):

            with self.subTest(changes=changes):

                invalid = replace(
                    managed,
                    media=replace(
                        managed.media,
                        **changes,
                    ),
                )

                with self.assertRaises(ValidationError):
                    self.bind([invalid])

    def test_untrusted_dictionary_rejected(self):

        with self.assertRaises(ValidationError):
            self.bind([{"reservation_id": "invalid"}])

    def test_batch_rolls_back_on_ownership_failure(self):

        first = self.managed()
        second = self.managed(owner=self.other)

        with self.assertRaises(PermissionDenied):
            self.bind([first, second])

        self.assertEqual(self.post.photos.count(), 0)

        self.assertFalse(
            PostPhoto.objects.filter(
                reservation_id=first.reservation_id,
            ).exists()
        )

    def test_existing_photos_survive_failed_batch(self):

        self.bind([self.managed()])

        with self.assertRaises(PermissionDenied):
            self.bind([
                self.managed(),
                self.managed(owner=self.other),
            ])

        self.assertEqual(self.post.photos.count(), 1)

    def test_binding_preserves_reservation_state(self):

        managed = self.managed()

        self.bind([managed])

        reservation = MediaReservation.objects.get(
            pk=managed.reservation_id,
        )

        self.assertEqual(
            reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(reservation.size, 100)
