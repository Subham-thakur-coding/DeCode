import importlib
import uuid

from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from media_security.models import MediaReservation


migration = importlib.import_module(
    "media_security.migrations."
    "0004_conservative_legacy_reservations"
)


class LegacyReservationDatabaseTests(TestCase):

    def setUp(self):

        self.user = get_user_model().objects.create_user(
            email="legacy-reservation@example.com",
            password="Temporary-QA-Password-123!",
        )

    def create_reservation(
        self,
        state="RESERVED",
        attempted_at=None,
        scope="CHAT",
    ):

        extension = (
            "webp"
            if scope == "COMMUNITY"
            else "txt"
        )

        return MediaReservation.objects.create(
            owner=self.user,
            scope=scope,
            state=state,
            size=1024,
            object_key=(
                f"{scope.lower()}/"
                f"{uuid.uuid4().hex}.{extension}"
            ),
            upload_attempted_at=attempted_at,
        )

    def apply_protection(self):

        return migration.protect_legacy_reservations(
            apps,
            SimpleNamespace(connection=connection),
        )

    def test_legacy_chat_reservation_protected(self):

        reservation = self.create_reservation()

        self.assertEqual(
            self.apply_protection(),
            1,
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.upload_attempted_at,
            reservation.created_at,
        )

        self.assertEqual(
            reservation.state,
            "RESERVED",
        )

    def test_legacy_community_reservation_protected(self):

        reservation = self.create_reservation(
            scope="COMMUNITY",
        )

        self.apply_protection()

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.upload_attempted_at,
            reservation.created_at,
        )

    def test_existing_attempt_timestamp_preserved(self):

        timestamp = timezone.now()

        reservation = self.create_reservation(
            attempted_at=timestamp,
        )

        self.assertEqual(
            self.apply_protection(),
            0,
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.upload_attempted_at,
            timestamp,
        )

    def test_other_reservation_states_unchanged(self):

        reservations = [
            self.create_reservation(state=state)
            for state in (
                "STORED",
                "CLEANUP",
                "RELEASED",
            )
        ]

        self.assertEqual(
            self.apply_protection(),
            0,
        )

        for reservation in reservations:

            original_state = reservation.state

            reservation.refresh_from_db()

            self.assertEqual(
                reservation.state,
                original_state,
            )

            self.assertIsNone(
                reservation.upload_attempted_at,
            )

    def test_storage_accounting_fields_preserved(self):

        reservation = self.create_reservation()

        original = (
            reservation.pk,
            reservation.owner_id,
            reservation.scope,
            reservation.state,
            reservation.size,
            reservation.object_key,
            reservation.created_at,
            reservation.updated_at,
        )

        self.apply_protection()

        reservation.refresh_from_db()

        self.assertEqual(
            (
                reservation.pk,
                reservation.owner_id,
                reservation.scope,
                reservation.state,
                reservation.size,
                reservation.object_key,
                reservation.created_at,
                reservation.updated_at,
            ),
            original,
        )

    def test_repeated_execution_is_idempotent(self):

        reservation = self.create_reservation()

        self.assertEqual(
            self.apply_protection(),
            1,
        )

        reservation.refresh_from_db()

        timestamp = reservation.upload_attempted_at

        self.assertEqual(
            self.apply_protection(),
            0,
        )

        reservation.refresh_from_db()

        self.assertEqual(
            reservation.upload_attempted_at,
            timestamp,
        )

    def test_reverse_operation_preserves_protection(self):

        reservation = self.create_reservation()

        self.apply_protection()

        migration.Migration.operations[0].reverse_code(
            apps,
            SimpleNamespace(connection=connection),
        )

        reservation.refresh_from_db()

        self.assertIsNotNone(
            reservation.upload_attempted_at,
        )

    def test_new_reservation_retains_normal_default(self):

        self.create_reservation()

        self.apply_protection()

        new_reservation = self.create_reservation()

        new_reservation.refresh_from_db()

        self.assertIsNone(
            new_reservation.upload_attempted_at,
        )
