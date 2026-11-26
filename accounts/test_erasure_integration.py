import json
import uuid

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from accounts.erasure_inspection import inspect_account_erasure
from community.models import GifRateCounter
from media_security.models import MediaReservation


class AccountErasureIntegrationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.owner = User.objects.create_user(
            email="erasure-owner@example.invalid",
            password=None,
            is_active=False,
        )

        cls.other = User.objects.create_user(
            email="erasure-other@example.invalid",
            password=None,
        )

        cls.admin = User.objects.create_user(
            email="erasure-admin@example.invalid",
            password=None,
            is_staff=True,
            is_superuser=True,
        )

        cls.create_reservation(
            cls.owner, "RESERVED", 100, attempted=True
        )
        cls.create_reservation(
            cls.owner, "RESERVED", 200
        )
        cls.create_reservation(
            cls.owner, "STORED", 300
        )
        cls.create_reservation(
            cls.owner, "CLEANUP", 400
        )
        cls.create_reservation(
            cls.owner, "RELEASED", 500
        )
        cls.create_reservation(
            cls.other, "STORED", 9000
        )

        GifRateCounter.objects.create(
            key=f"klipy:user:{cls.owner.pk}",
            window=100,
            count=3,
        )

        GifRateCounter.objects.create(
            key="klipy:global",
            window=100,
            count=10,
        )

    @classmethod
    def create_reservation(
        cls, owner, state, size, attempted=False
    ):
        return MediaReservation.objects.create(
            owner=owner,
            scope="CHAT",
            state=state,
            size=size,
            object_key=f"chat/{uuid.uuid4().hex}.txt",
            upload_attempted_at=(
                timezone.now() if attempted else None
            ),
        )

    def test_actual_reservation_counts(self):
        result = inspect_account_erasure(
            user_id=self.owner.pk
        )

        self.assertEqual(
            result["reservation_states"],
            {
                "RESERVED": 2,
                "STORED": 1,
                "CLEANUP": 1,
                "RELEASED": 1,
            },
        )

    def test_retained_bytes_exclude_released_and_other_users(self):
        result = inspect_account_erasure(
            user_id=self.owner.pk
        )
        self.assertEqual(result["retained_bytes"], 1000)

    def test_uncertain_upload_count(self):
        result = inspect_account_erasure(
            user_id=self.owner.pk
        )
        self.assertEqual(result["uncertain_uploads"], 1)

    def test_gif_counter_isolation(self):
        owner = inspect_account_erasure(
            user_id=self.owner.pk
        )
        other = inspect_account_erasure(
            user_id=self.other.pk
        )

        self.assertTrue(owner["gif_counter_present"])
        self.assertFalse(other["gif_counter_present"])

    def test_privileged_account_identification(self):
        result = inspect_account_erasure(
            user_id=self.admin.pk
        )

        self.assertTrue(result["privileged"])
        self.assertFalse(
            result["automatic_erasure_authorized"]
        )

    def test_empty_account_media(self):
        result = inspect_account_erasure(
            user_id=self.admin.pk
        )

        self.assertEqual(result["retained_bytes"], 0)
        self.assertEqual(result["uncertain_uploads"], 0)
        self.assertEqual(
            sum(result["reservation_states"].values()), 0
        )

    def test_command_returns_valid_json(self):
        output = StringIO()

        call_command(
            "inspect_account_erasure",
            user_id=self.owner.pk,
            stdout=output,
        )

        result = json.loads(output.getvalue())

        self.assertEqual(result["user_id"], self.owner.pk)
        self.assertFalse(result["active"])
        self.assertFalse(
            result["automatic_erasure_authorized"]
        )

    def test_missing_account_rejected(self):
        with self.assertRaises(CommandError):
            call_command(
                "inspect_account_erasure",
                user_id=9223372036854775807,
                stdout=StringIO(),
            )

    def test_inspection_preserves_database_records(self):
        User = get_user_model()

        before_users = list(
            User.objects.order_by("pk").values()
        )
        before_media = list(
            MediaReservation.objects.order_by("pk").values()
        )
        before_counters = list(
            GifRateCounter.objects.order_by("pk").values()
        )

        call_command(
            "inspect_account_erasure",
            user_id=self.owner.pk,
            stdout=StringIO(),
        )

        self.assertEqual(
            before_users,
            list(User.objects.order_by("pk").values()),
        )
        self.assertEqual(
            before_media,
            list(
                MediaReservation.objects.order_by("pk").values()
            ),
        )
        self.assertEqual(
            before_counters,
            list(
                GifRateCounter.objects.order_by("pk").values()
            ),
        )

    def test_other_account_storage_is_independent(self):
        result = inspect_account_erasure(
            user_id=self.other.pk
        )

        self.assertEqual(result["retained_bytes"], 9000)
        self.assertEqual(result["uncertain_uploads"], 0)
        self.assertTrue(result["active"])
        self.assertTrue(
            result["manual_dependency_review_required"]
        )
