from unittest.mock import patch

from django.db import DatabaseError, transaction
from django.test import TransactionTestCase

from media_security.budget_enforcement import (
    authorize_cleanup_request,
    authorize_signed_url_request,
    authorize_upload_request,
)
from media_security.exceptions import MediaStorageError
from media_security.models import MediaRequestBudget
from media_security.request_budget import (
    CLASS_B_CLEANUP_RESERVE,
    MONTHLY_CLASS_A_LIMIT,
    MONTHLY_CLASS_B_LIMIT,
    current_budget_month,
    inspect_request_budget,
)


class BudgetEnforcementTests(TransactionTestCase):

    def test_upload_budget_is_committed(self):

        authorize_upload_request()

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            3,
        )

    def test_signed_url_budget_is_committed(self):

        authorize_signed_url_request()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            1,
        )

    def test_cleanup_budget_is_committed(self):

        authorize_cleanup_request()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            3,
        )

    def test_exhausted_upload_budget_fails_closed(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT,
        )

        with self.assertRaises(MediaStorageError):

            authorize_upload_request()

    def test_exhausted_preview_budget_fails_closed(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
            ),
        )

        with self.assertRaises(MediaStorageError):

            authorize_signed_url_request()

    def test_cleanup_reserve_remains_available(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
            ),
        )

        authorize_cleanup_request()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            MONTHLY_CLASS_B_LIMIT
            - CLASS_B_CLEANUP_RESERVE
            + 3,
        )

    def test_exhausted_cleanup_budget_fails_closed(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=MONTHLY_CLASS_B_LIMIT,
        )

        with self.assertRaises(MediaStorageError):

            authorize_cleanup_request()

    def test_database_failure_fails_closed(self):

        with patch(
            "media_security.budget_enforcement."
            "reserve_upload_requests",
            side_effect=DatabaseError(
                "Simulated database failure"
            ),
        ):

            with self.assertRaises(MediaStorageError):

                authorize_upload_request()

    def test_nested_transaction_fails_closed(self):

        with transaction.atomic():

            with self.assertRaises(MediaStorageError):

                authorize_signed_url_request()

        self.assertFalse(
            MediaRequestBudget.objects.exists()
        )

    def test_later_transaction_failure_does_not_refund(self):

        authorize_upload_request()

        try:

            with transaction.atomic():

                raise RuntimeError(
                    "Simulated remote operation failure"
                )

        except RuntimeError:

            pass

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            3,
        )
