import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import (
    connection,
    connections,
    close_old_connections,
)
from django.test import TransactionTestCase
from django.utils import timezone

from community.media_recovery import (
    schedule_stale_community_orphan,
)
from community.models import CommunityPost, PostPhoto
from community.photo_services import bind_uploaded_photos

from media_security.lifecycle import (
    ManagedMedia,
    cleanup_media,
)
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY
from media_security.storage import StoredMedia


@skipUnless(
    connection.vendor == "postgresql",
    "PostgreSQL row-level locking required.",
)
class CommunityRecoveryConcurrencyTests(
    TransactionTestCase
):

    def setUp(self):

        self.author = (
            get_user_model().objects.create_user(
                email="recovery-race@example.invalid",
            )
        )

        self.post = CommunityPost.objects.create(
            author=self.author,
            content="Concurrent recovery test.",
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

        self.age(reservation.pk)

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

    def age(self, reservation_id):

        MediaReservation.objects.filter(
            pk=reservation_id,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(hours=25)
            ),
        )

    def bind(self, managed):

        try:

            bind_uploaded_photos(
                user=self.author,
                post_id=self.post.pk,
                managed_photos=[managed],
            )

        except ValidationError:

            return False

        return True

    def state(self, managed):

        return MediaReservation.objects.get(
            pk=managed.reservation_id,
        ).state

    def race(self, first, second):

        barrier = Barrier(2)

        def worker(operation):

            close_old_connections()

            try:

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET lock_timeout = '15s'"
                    )

                    cursor.execute(
                        "SET statement_timeout = '30s'"
                    )

                barrier.wait(timeout=15)

                return operation()

            finally:

                connections.close_all()

        with ThreadPoolExecutor(
            max_workers=2
        ) as executor:

            first_future = executor.submit(
                worker,
                first,
            )

            second_future = executor.submit(
                worker,
                second,
            )

            return (
                first_future.result(timeout=60),
                second_future.result(timeout=60),
            )

    def test_binding_races_with_orphan_recovery(self):

        managed = self.managed()

        bound, scheduled = self.race(
            lambda: self.bind(managed),
            lambda: schedule_stale_community_orphan(
                managed.reservation_id
            ),
        )

        self.assertNotEqual(
            bound,
            scheduled,
        )

        exists = PostPhoto.objects.filter(
            reservation_id=managed.reservation_id,
        ).exists()

        self.assertEqual(exists, bound)

        expected = (
            MediaReservation.State.STORED
            if bound
            else MediaReservation.State.CLEANUP
        )

        self.assertEqual(
            self.state(managed),
            expected,
        )

    def test_concurrent_orphan_recovery_schedules_once(self):

        managed = self.managed()

        def recover():

            return schedule_stale_community_orphan(
                managed.reservation_id
            )

        results = self.race(
            recover,
            recover,
        )

        self.assertEqual(
            sorted(results),
            [False, True],
        )

        self.assertEqual(
            self.state(managed),
            MediaReservation.State.CLEANUP,
        )

    def test_binding_first_protects_photo(self):

        managed = self.managed()

        self.assertTrue(
            self.bind(managed)
        )

        self.assertFalse(
            schedule_stale_community_orphan(
                managed.reservation_id
            )
        )

        self.assertEqual(
            self.state(managed),
            MediaReservation.State.STORED,
        )

        self.assertTrue(
            PostPhoto.objects.filter(
                reservation_id=managed.reservation_id,
            ).exists()
        )

    def test_recovery_first_prevents_binding(self):

        managed = self.managed()

        self.assertTrue(
            schedule_stale_community_orphan(
                managed.reservation_id
            )
        )

        self.assertFalse(
            self.bind(managed)
        )

        self.assertFalse(
            PostPhoto.objects.filter(
                reservation_id=managed.reservation_id,
            ).exists()
        )

        self.assertEqual(
            self.state(managed),
            MediaReservation.State.CLEANUP,
        )

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_concurrent_physical_cleanup_deletes_once(
        self,
        storage_class,
    ):

        managed = self.managed()

        self.assertTrue(
            schedule_stale_community_orphan(
                managed.reservation_id
            )
        )

        self.age(managed.reservation_id)

        storage = storage_class.return_value

        storage.confirm_deleted.return_value = True

        def cleanup():

            return cleanup_media(
                managed.reservation_id
            )

        results = self.race(
            cleanup,
            cleanup,
        )

        self.assertEqual(
            results,
            (True, True),
        )

        storage.delete.assert_called_once_with(
            managed.media.key
        )

        storage.confirm_deleted.assert_called_once_with(
            managed.media.key
        )

        self.assertEqual(
            self.state(managed),
            MediaReservation.State.RELEASED,
        )

    @patch("media_security.lifecycle.R2MediaStorage")
    def test_concurrent_cleanup_preserves_bound_photo(
        self,
        storage_class,
    ):

        managed = self.managed()

        self.assertTrue(
            self.bind(managed)
        )

        # Simulate an inconsistent cleanup state.
        # The protected reference must still prevent
        # any physical deletion.
        MediaReservation.objects.filter(
            pk=managed.reservation_id,
        ).update(
            state=MediaReservation.State.CLEANUP,
        )

        self.age(managed.reservation_id)

        def cleanup():

            return cleanup_media(
                managed.reservation_id
            )

        results = self.race(
            cleanup,
            cleanup,
        )

        self.assertEqual(
            results,
            (False, False),
        )

        storage_class.assert_not_called()

        self.assertTrue(
            PostPhoto.objects.filter(
                reservation_id=managed.reservation_id,
            ).exists()
        )

        self.assertEqual(
            self.state(managed),
            MediaReservation.State.CLEANUP,
        )
