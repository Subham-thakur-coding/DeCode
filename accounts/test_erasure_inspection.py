from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from accounts.erasure_inspection import inspect_account_erasure


class AccountErasureInspectionTests(SimpleTestCase):

    def test_invalid_identifiers(self):
        for value in (None, True, False, 0, -1, "1", 2**63):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    inspect_account_erasure(user_id=value)

    @patch("accounts.erasure_inspection.GifRateCounter")
    @patch("accounts.erasure_inspection.storage_usage")
    @patch("accounts.erasure_inspection.MediaReservation.objects")
    @patch("accounts.erasure_inspection.get_user_model")
    def test_read_only_inspection(
        self, get_user_model, reservations, usage, counters
    ):
        user = SimpleNamespace(
            pk=42,
            is_active=False,
            is_staff=False,
            is_superuser=False,
        )

        get_user_model.return_value.objects.get.return_value = user

        rows = reservations.filter.return_value
        rows.filter.return_value.count.return_value = 2

        usage.return_value = 5000
        counters.objects.filter.return_value.exists.return_value = True

        result = inspect_account_erasure(user_id=42)

        self.assertEqual(result["user_id"], 42)
        self.assertFalse(result["active"])
        self.assertFalse(result["privileged"])
        self.assertEqual(result["retained_bytes"], 5000)
        self.assertEqual(result["uncertain_uploads"], 2)
        self.assertTrue(result["gif_counter_present"])
        self.assertFalse(result["automatic_erasure_authorized"])
        self.assertTrue(result["manual_dependency_review_required"])

        self.assertEqual(
            set(result["reservation_states"]),
            {"RESERVED", "STORED", "CLEANUP", "RELEASED"},
        )

        reservations.filter.assert_called_once_with(owner_id=42)
        counters.objects.filter.assert_called_once_with(
            key="klipy:user:42"
        )
        usage.assert_called_once_with(owner=user)

        rows.delete.assert_not_called()
        rows.update.assert_not_called()
        counters.objects.filter.return_value.delete.assert_not_called()

    @patch("accounts.erasure_inspection.GifRateCounter")
    @patch("accounts.erasure_inspection.storage_usage")
    @patch("accounts.erasure_inspection.MediaReservation.objects")
    @patch("accounts.erasure_inspection.get_user_model")
    def test_privileged_account_never_authorized(
        self, get_user_model, reservations, usage, counters
    ):
        get_user_model.return_value.objects.get.return_value = (
            SimpleNamespace(
                pk=1,
                is_active=True,
                is_staff=True,
                is_superuser=True,
            )
        )

        reservations.filter.return_value.filter.return_value.count.return_value = 0
        usage.return_value = 0
        counters.objects.filter.return_value.exists.return_value = False

        result = inspect_account_erasure(user_id=1)

        self.assertTrue(result["privileged"])
        self.assertFalse(result["automatic_erasure_authorized"])
