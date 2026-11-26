from django.test import TransactionTestCase

from media_security.models import MediaRequestBudget
from media_security.request_budget import (
    CLASS_A,
    CLASS_B,
    CLASS_B_CLEANUP_RESERVE,
    MONTHLY_CLASS_A_LIMIT,
    MONTHLY_CLASS_B_LIMIT,
    MediaRequestBudgetExceeded,
    consume_request_budget,
    current_budget_month,
    inspect_request_budget,
    reserve_cleanup_requests,
    reserve_signed_url_request,
    reserve_upload_requests,
)


class MediaRequestEnforcementTests(TransactionTestCase):

    def test_upload_reserves_three_units(self):

        reserve_upload_requests()

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            3,
        )

    def test_signed_url_reserves_one_unit(self):

        reserve_signed_url_request()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            1,
        )

    def test_cleanup_reserves_three_units(self):

        reserve_cleanup_requests()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            3,
        )

    def test_upload_budget_exhaustion(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT - 2,
        )

        with self.assertRaises(MediaRequestBudgetExceeded):

            reserve_upload_requests()

    def test_normal_requests_preserve_cleanup_capacity(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
            ),
        )

        with self.assertRaises(MediaRequestBudgetExceeded):

            reserve_signed_url_request()

    def test_cleanup_can_use_reserved_capacity(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
            ),
        )

        result = reserve_cleanup_requests()

        self.assertEqual(
            result["remaining"],
            CLASS_B_CLEANUP_RESERVE - 3,
        )

    def test_cleanup_cannot_exceed_total_budget(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=MONTHLY_CLASS_B_LIMIT - 2,
        )

        with self.assertRaises(MediaRequestBudgetExceeded):

            reserve_cleanup_requests()

    def test_invalid_cleanup_flag_rejected(self):

        for flag in (None, 1, "true"):

            with self.subTest(flag=flag):

                with self.assertRaises(ValueError):

                    consume_request_budget(
                        CLASS_B,
                        cleanup=flag,
                    )

    def test_cleanup_cannot_consume_class_a(self):

        with self.assertRaises(ValueError):

            consume_request_budget(
                CLASS_A,
                cleanup=True,
            )

    def test_normal_remaining_excludes_cleanup_reserve(self):

        result = inspect_request_budget()

        self.assertEqual(
            result["class_b_normal_remaining"],
            MONTHLY_CLASS_B_LIMIT
            - CLASS_B_CLEANUP_RESERVE,
        )

    def test_cleanup_consumption_is_not_refunded(self):

        reserve_cleanup_requests()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            3,
        )

    def test_exact_normal_limit_allowed(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
                - 1
            ),
        )

        result = reserve_signed_url_request()

        self.assertEqual(result["remaining"], 0)
