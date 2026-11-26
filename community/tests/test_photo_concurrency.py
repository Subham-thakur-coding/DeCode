import uuid

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import (
    close_old_connections,
    connection,
    connections,
)
from django.test import TransactionTestCase

from community.models import CommunityPost, PostPhoto
from community.photo_services import bind_uploaded_photos

from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY
from media_security.storage import StoredMedia


@skipUnless(
    connection.vendor == "postgresql",
    "PostgreSQL row-level locking is required.",
)
class CommunityPhotoConcurrencyTests(TransactionTestCase):

    def setUp(self):

        self.author = get_user_model().objects.create_user(
            email="concurrent-author@example.invalid",
        )

        self.post = CommunityPost.objects.create(
            author=self.author,
            content="Concurrent photograph binding.",
        )

        self.second_post = CommunityPost.objects.create(
            author=self.author,
            content="Independent photograph binding.",
        )

    def managed(self):

        reservation = MediaReservation.objects.create(
            owner=self.author,
            scope=COMMUNITY,
            state=MediaReservation.State.STORED,
            size=100,
            object_key=(
                "community/"
                + uuid.uuid4().hex
                + ".webp"
            ),
        )

        return ManagedMedia(
            reservation_id=reservation.pk,
            media=StoredMedia(
                scope=COMMUNITY,
                key=reservation.object_key,
                filename="photo.webp",
                content_type="image/webp",
                size=100,
                sha256="a" * 64,
                is_image=True,
            ),
        )

    def bind(self, post, photos):

        return bind_uploaded_photos(
            user=self.author,
            post_id=post.pk,
            managed_photos=photos,
        )

    def race(self, first, second):

        barrier = Barrier(2)
        user_id = self.author.pk

        def worker(post_id, photos):

            close_old_connections()

            try:

                user = get_user_model().objects.get(
                    pk=user_id,
                )

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET lock_timeout = '15s'"
                    )

                    cursor.execute(
                        "SET statement_timeout = '30s'"
                    )

                barrier.wait(timeout=15)

                try:

                    result = bind_uploaded_photos(
                        user=user,
                        post_id=post_id,
                        managed_photos=photos,
                    )

                except ValidationError:

                    return ("rejected", ())

                return (
                    "success",
                    tuple(photo.pk for photo in result),
                )

            finally:

                connections.close_all()

        with ThreadPoolExecutor(
            max_workers=2,
        ) as executor:

            first_future = executor.submit(
                worker,
                first[0],
                first[1],
            )

            second_future = executor.submit(
                worker,
                second[0],
                second[1],
            )

            return [
                first_future.result(timeout=60),
                second_future.result(timeout=60),
            ]

    def assert_one_success(self, results):

        self.assertCountEqual(
            [result[0] for result in results],
            ["success", "rejected"],
        )

    def assert_positions(self, post, expected):

        self.assertEqual(
            list(
                PostPhoto.objects.filter(
                    post=post,
                ).order_by(
                    "position",
                ).values_list(
                    "position",
                    flat=True,
                )
            ),
            expected,
        )

    def test_concurrent_final_photo_position(self):

        self.bind(
            self.post,
            [self.managed() for _ in range(3)],
        )

        first = self.managed()
        second = self.managed()

        results = self.race(
            (self.post.pk, [first]),
            (self.post.pk, [second]),
        )

        self.assert_one_success(results)

        self.assert_positions(
            self.post,
            [1, 2, 3, 4],
        )

        self.assertEqual(
            PostPhoto.objects.filter(
                reservation_id__in=[
                    first.reservation_id,
                    second.reservation_id,
                ],
            ).count(),
            1,
        )

    def test_concurrent_three_photo_batches(self):

        first = [
            self.managed() for _ in range(3)
        ]

        second = [
            self.managed() for _ in range(3)
        ]

        results = self.race(
            (self.post.pk, first),
            (self.post.pk, second),
        )

        self.assert_one_success(results)

        self.assert_positions(
            self.post,
            [1, 2, 3],
        )

        counts = []

        for batch in (first, second):

            counts.append(
                PostPhoto.objects.filter(
                    reservation_id__in=[
                        item.reservation_id
                        for item in batch
                    ],
                ).count()
            )

        self.assertCountEqual(counts, [0, 3])

    def test_concurrent_same_reservation_same_post(self):

        managed = self.managed()

        results = self.race(
            (self.post.pk, [managed]),
            (self.post.pk, [managed]),
        )

        self.assert_one_success(results)

        self.assert_positions(self.post, [1])

        self.assertEqual(
            PostPhoto.objects.filter(
                reservation_id=managed.reservation_id,
            ).count(),
            1,
        )

    def test_concurrent_same_reservation_different_posts(self):

        managed = self.managed()

        results = self.race(
            (self.post.pk, [managed]),
            (self.second_post.pk, [managed]),
        )

        self.assert_one_success(results)

        self.assertEqual(
            PostPhoto.objects.filter(
                reservation_id=managed.reservation_id,
            ).count(),
            1,
        )

        self.assertEqual(
            PostPhoto.objects.count(),
            1,
        )

    def test_concurrent_independent_posts(self):

        first = self.managed()
        second = self.managed()

        results = self.race(
            (self.post.pk, [first]),
            (self.second_post.pk, [second]),
        )

        self.assertEqual(
            [result[0] for result in results],
            ["success", "success"],
        )

        self.assert_positions(self.post, [1])
        self.assert_positions(self.second_post, [1])

    def test_concurrent_two_photo_batches(self):

        first = [
            self.managed() for _ in range(2)
        ]

        second = [
            self.managed() for _ in range(2)
        ]

        results = self.race(
            (self.post.pk, first),
            (self.post.pk, second),
        )

        self.assertEqual(
            [result[0] for result in results],
            ["success", "success"],
        )

        self.assert_positions(
            self.post,
            [1, 2, 3, 4],
        )

        for batch in (first, second):

            positions = list(
                PostPhoto.objects.filter(
                    reservation_id__in=[
                        item.reservation_id
                        for item in batch
                    ],
                ).order_by(
                    "position",
                ).values_list(
                    "position",
                    flat=True,
                )
            )

            self.assertIn(
                positions,
                ([1, 2], [3, 4]),
            )

        self.assertEqual(
            MediaReservation.objects.filter(
                state=MediaReservation.State.STORED,
            ).count(),
            4,
        )
