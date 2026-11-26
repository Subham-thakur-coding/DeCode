import io
import uuid

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TransactionTestCase
from django.utils import timezone

from community.media_recovery import (
    recover_community_orphans,
    schedule_stale_community_orphan,
)
from community.models import CommunityPost, PostPhoto
from media_security.exceptions import MediaStorageError
from media_security.models import MediaReservation
from media_security.policy import COMMUNITY, CHAT
from media_security.quotas import storage_usage


class CommunityOrphanRecoveryTests(TransactionTestCase):

    def setUp(self):

        self.author = (
            get_user_model().objects.create_user(
                email="orphan-author@example.invalid",
            )
        )

        self.post = CommunityPost.objects.create(
            author=self.author,
            content="Community recovery test.",
        )

        self.remote_patch = patch(
            "media_security.lifecycle.R2MediaStorage",
            side_effect=AssertionError(
                "Unexpected remote storage operation."
            ),
        )

        self.remote = self.remote_patch.start()

        self.addCleanup(
            self.remote_patch.stop
        )

    def reservation(
        self,
        *,
        scope=COMMUNITY,
        state=MediaReservation.State.STORED,
        age_hours=25,
    ):

        reservation = MediaReservation.objects.create(
            owner=self.author,
            scope=scope,
            state=state,
            size=100,
            object_key=(
                scope.lower()
                + "/"
                + uuid.uuid4().hex
                + ".webp"
            ),
        )

        MediaReservation.objects.filter(
            pk=reservation.pk,
        ).update(
            updated_at=(
                timezone.now()
                - timedelta(hours=age_hours)
            ),
        )

        reservation.refresh_from_db()

        return reservation

    def bind(self, reservation):

        return PostPhoto.objects.create(
            post=self.post,
            reservation=reservation,
            position=1,
            filename="photo.webp",
            content_type="image/webp",
            size=reservation.size,
            sha256="a" * 64,
        )

    def assert_state(self, reservation, state):

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.state,
            state,
        )

    def test_dry_run_preserves_reservation(self):

        reservation = self.reservation()

        result = recover_community_orphans()

        self.assertEqual(
            result,
            {
                "dry_run": True,
                "candidates": 1,
                "scheduled": 0,
                "skipped": 0,
            },
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_execute_schedules_stale_orphan(self):

        reservation = self.reservation()

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["scheduled"],
            1,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.CLEANUP,
        )

    def test_recent_upload_preserved(self):

        reservation = self.reservation(
            age_hours=23,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_published_post_photo_preserved(self):

        reservation = self.reservation()

        self.bind(reservation)

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_hidden_post_photo_preserved(self):

        reservation = self.reservation()

        self.bind(reservation)

        CommunityPost.objects.filter(
            pk=self.post.pk,
        ).update(
            status=CommunityPost.Status.HIDDEN,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_chat_reservation_ignored(self):

        reservation = self.reservation(
            scope=CHAT,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_reserved_upload_preserved(self):

        reservation = self.reservation(
            state=MediaReservation.State.RESERVED,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.RESERVED,
        )

    def test_existing_cleanup_ignored(self):

        reservation = self.reservation(
            state=MediaReservation.State.CLEANUP,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.CLEANUP,
        )

    def test_released_reservation_ignored(self):

        reservation = self.reservation(
            state=MediaReservation.State.RELEASED,
        )

        result = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            result["candidates"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.RELEASED,
        )

    def test_oldest_first_and_batch_limit(self):

        oldest = self.reservation(
            age_hours=72,
        )

        second = self.reservation(
            age_hours=48,
        )

        third = self.reservation(
            age_hours=25,
        )

        result = recover_community_orphans(
            execute=True,
            limit=2,
        )

        self.assertEqual(
            result["scheduled"],
            2,
        )

        for reservation in (oldest, second):

            self.assert_state(
                reservation,
                MediaReservation.State.CLEANUP,
            )

        self.assert_state(
            third,
            MediaReservation.State.STORED,
        )

    def test_invalid_limits_rejected(self):

        for value in (
            True, False, 0, -1, 101, "10", None,
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError):

                    recover_community_orphans(
                        limit=value,
                    )

    def test_invalid_execution_mode_rejected(self):

        for value in (1, 0, "true", None):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError):

                    recover_community_orphans(
                        execute=value,
                    )

    def test_missing_reservation_ignored(self):

        self.assertFalse(
            schedule_stale_community_orphan(
                uuid.uuid4()
            )
        )

    def test_invalid_reservation_id_rejected(self):

        with self.assertRaises(ValidationError):

            schedule_stale_community_orphan(
                "invalid"
            )

    def test_reference_rechecked_before_scheduling(self):

        reservation = self.reservation()

        self.bind(reservation)

        self.assertFalse(
            schedule_stale_community_orphan(
                reservation.pk
            )
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_age_rechecked_before_scheduling(self):

        reservation = self.reservation()

        MediaReservation.objects.filter(
            pk=reservation.pk,
        ).update(
            updated_at=timezone.now(),
        )

        self.assertFalse(
            schedule_stale_community_orphan(
                reservation.pk
            )
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_repeated_recovery_is_idempotent(self):

        reservation = self.reservation()

        first = recover_community_orphans(
            execute=True,
        )

        second = recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            first["scheduled"],
            1,
        )

        self.assertEqual(
            second["scheduled"],
            0,
        )

        self.assert_state(
            reservation,
            MediaReservation.State.CLEANUP,
        )

    def test_cleanup_preserves_storage_quota(self):

        self.reservation()

        before = storage_usage(
            self.author
        )

        recover_community_orphans(
            execute=True,
        )

        self.assertEqual(
            storage_usage(self.author),
            before,
        )

        self.remote.assert_not_called()

    def test_atomic_recovery_rejected(self):

        with transaction.atomic():

            with self.assertRaises(MediaStorageError):

                recover_community_orphans(
                    execute=True,
                )

    def test_management_command_dry_run(self):

        reservation = self.reservation()

        output = io.StringIO()

        call_command(
            "recover_community_orphans",
            stdout=output,
        )

        self.assertIn(
            "Mode: DRY RUN",
            output.getvalue(),
        )

        self.assert_state(
            reservation,
            MediaReservation.State.STORED,
        )

    def test_management_command_execute(self):

        reservation = self.reservation()

        output = io.StringIO()

        call_command(
            "recover_community_orphans",
            execute=True,
            limit=1,
            stdout=output,
        )

        self.assertIn(
            "Scheduled: 1",
            output.getvalue(),
        )

        self.assert_state(
            reservation,
            MediaReservation.State.CLEANUP,
        )

        self.remote.assert_not_called()

    def test_management_command_invalid_limit(self):

        with self.assertRaises(CommandError):

            call_command(
                "recover_community_orphans",
                limit=101,
                stdout=io.StringIO(),
            )
