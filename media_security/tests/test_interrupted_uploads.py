import uuid

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from media_security.interrupted_uploads import (
    inspect_interrupted_uploads,
)
from media_security.models import MediaReservation
from media_security.quotas import storage_usage


class InterruptedUploadInspectionTests(TestCase):

    def setUp(self):

        self.user = get_user_model().objects.create_user(
            email="interrupted-media@example.com",
            password=None,
        )

    def reservation(
        self,
        *,
        state=MediaReservation.State.RESERVED,
        hours=25,
        scope="CHAT",
        size=100,
    ):

        extension = (
            ".webp" if scope == "COMMUNITY" else ".txt"
        )

        item = MediaReservation.objects.create(
            owner=self.user,
            scope=scope,
            state=state,
            size=size,
            object_key=(
                scope.lower()
                + "/"
                + uuid.uuid4().hex
                + extension
            ),
        )

        MediaReservation.objects.filter(
            pk=item.pk
        ).update(
            updated_at=(
                timezone.now() - timedelta(hours=hours)
            )
        )

        item.refresh_from_db()

        return item

    def test_empty_inspection(self):

        result = inspect_interrupted_uploads()

        self.assertEqual(result["stale_reserved"], 0)
        self.assertEqual(result["retained_bytes"], 0)
        self.assertEqual(result["selected"], 0)
        self.assertFalse(result["automatic_release"])

    def test_stale_reserved_detected(self):

        item = self.reservation()

        result = inspect_interrupted_uploads()

        self.assertEqual(result["stale_reserved"], 1)
        self.assertEqual(result["retained_bytes"], 100)
        self.assertEqual(
            result["reservations"][0]["id"],
            item.pk,
        )

    def test_recent_reservation_excluded(self):

        self.reservation(hours=1)

        result = inspect_interrupted_uploads()

        self.assertEqual(result["stale_reserved"], 0)

    def test_other_states_excluded(self):

        for state in (
            MediaReservation.State.STORED,
            MediaReservation.State.CLEANUP,
            MediaReservation.State.RELEASED,
        ):
            self.reservation(state=state)

        result = inspect_interrupted_uploads()

        self.assertEqual(result["stale_reserved"], 0)

    def test_both_scopes_are_counted(self):

        self.reservation(scope="CHAT", size=100)

        self.reservation(
            scope="COMMUNITY",
            size=200,
        )

        result = inspect_interrupted_uploads()

        self.assertEqual(result["stale_reserved"], 2)
        self.assertEqual(result["retained_bytes"], 300)

    def test_bounded_oldest_first_inspection(self):

        oldest = self.reservation(hours=72)

        self.reservation(hours=48)
        self.reservation(hours=25)

        result = inspect_interrupted_uploads(limit=1)

        self.assertEqual(result["stale_reserved"], 3)
        self.assertEqual(result["selected"], 1)
        self.assertTrue(result["has_more"])

        self.assertEqual(
            result["reservations"][0]["id"],
            oldest.pk,
        )

    def test_invalid_limits_rejected(self):

        for limit in (0, -1, 101, True, None, "10"):

            with self.subTest(limit=limit):

                with self.assertRaises(ValueError):

                    inspect_interrupted_uploads(
                        limit=limit
                    )

        with self.assertRaises(CommandError):

            call_command(
                "inspect_interrupted_media",
                limit=0,
            )

    def test_command_preserves_state_and_quota(self):

        item = self.reservation()

        before = storage_usage()

        output = StringIO()

        with patch(
            "media_security.storage.R2MediaStorage"
        ) as storage:

            call_command(
                "inspect_interrupted_media",
                stdout=output,
            )

            storage.assert_not_called()

        item.refresh_from_db()

        self.assertEqual(
            item.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(storage_usage(), before)

        self.assertIn(
            "Automatic release: DISABLED",
            output.getvalue(),
        )

        self.assertNotIn(
            self.user.email,
            output.getvalue(),
        )

        self.assertNotIn(
            item.object_key,
            output.getvalue(),
        )
