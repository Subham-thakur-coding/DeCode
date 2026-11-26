import importlib

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase


migration = importlib.import_module(
    "media_security.migrations."
    "0004_conservative_legacy_reservations"
)


class LegacyReservationMigrationTests(SimpleTestCase):

    def setUp(self):

        self.apps = Mock()

        self.reservation = (
            self.apps.get_model.return_value
        )

        self.editor = SimpleNamespace(
            connection=SimpleNamespace(
                alias="isolated_test"
            )
        )

        self.manager = (
            self.reservation.objects.using.return_value
        )

        self.queryset = (
            self.manager.filter.return_value
        )

    def run_migration(self):

        return migration.protect_legacy_reservations(
            self.apps,
            self.editor,
        )

    def test_historical_model_used(self):

        self.run_migration()

        self.apps.get_model.assert_called_once_with(
            "media_security",
            "MediaReservation",
        )

    def test_correct_database_alias(self):

        self.run_migration()

        self.reservation.objects.using.assert_called_once_with(
            "isolated_test"
        )

    def test_only_uncertain_reserved_rows_selected(self):

        self.run_migration()

        self.manager.filter.assert_called_once_with(
            state="RESERVED",
            upload_attempted_at__isnull=True,
        )

    def test_only_attempt_timestamp_updated(self):

        self.run_migration()

        self.queryset.update.assert_called_once()

        changes = self.queryset.update.call_args.kwargs

        self.assertEqual(
            set(changes),
            {"upload_attempted_at"},
        )

        self.assertEqual(
            changes["upload_attempted_at"].name,
            "created_at",
        )

    def test_no_matching_reservations(self):

        self.queryset.update.return_value = 0

        self.assertEqual(
            self.run_migration(),
            0,
        )

    def test_existing_reservations_classified(self):

        self.queryset.update.return_value = 12

        self.assertEqual(
            self.run_migration(),
            12,
        )

    def test_reverse_does_not_clear_attempt_markers(self):

        operation = migration.Migration.operations[0]

        self.assertIsNone(
            operation.reverse_code(
                self.apps,
                self.editor,
            )
        )

        self.apps.get_model.assert_not_called()
