from datetime import UTC, date, datetime
from unittest.mock import patch

from django.db import transaction
from django.test import TransactionTestCase

from media_security.models import MediaRequestBudget
from media_security.request_budget import (
    CLASS_A,
    CLASS_B,
    MONTHLY_CLASS_A_LIMIT,
    MONTHLY_CLASS_B_LIMIT,
    CLASS_B_CLEANUP_RESERVE,
    MediaRequestBudgetExceeded,
    consume_request_budget,
    current_budget_month,
    inspect_request_budget,
)


MODULE = "media_security.request_budget"


class MediaRequestBudgetTests(TransactionTestCase):

    def test_empty_budget_inspection_is_read_only(self):

        result = inspect_request_budget()

        self.assertEqual(result["class_a_used"], 0)
        self.assertEqual(result["class_b_used"], 0)

        self.assertEqual(
            MediaRequestBudget.objects.count(),
            0,
        )

    def test_class_a_consumption(self):

        result = consume_request_budget(
            CLASS_A,
            units=2,
        )

        self.assertEqual(result["consumed"], 2)

        self.assertEqual(
            result["remaining"],
            MONTHLY_CLASS_A_LIMIT - 2,
        )

    def test_class_b_consumption(self):

        result = consume_request_budget(
            CLASS_B,
            units=3,
        )

        self.assertEqual(result["consumed"], 3)

        self.assertEqual(
            result["remaining"],
            MONTHLY_CLASS_B_LIMIT - CLASS_B_CLEANUP_RESERVE - 3,
        )

    def test_independent_operation_categories(self):

        consume_request_budget(CLASS_A, units=4)
        consume_request_budget(CLASS_B, units=7)

        result = inspect_request_budget()

        self.assertEqual(result["class_a_used"], 4)
        self.assertEqual(result["class_b_used"], 7)

    def test_consumption_accumulates(self):

        consume_request_budget(CLASS_A, units=2)
        consume_request_budget(CLASS_A, units=3)

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            5,
        )

        self.assertEqual(
            MediaRequestBudget.objects.count(),
            1,
        )

    def test_exact_class_a_limit_is_allowed(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT - 1,
        )

        result = consume_request_budget(CLASS_A)

        self.assertEqual(result["remaining"], 0)

    def test_class_a_overflow_is_rejected(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT,
        )

        with self.assertRaises(MediaRequestBudgetExceeded):

            consume_request_budget(CLASS_A)

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            MONTHLY_CLASS_A_LIMIT,
        )

    def test_class_b_overflow_is_rejected(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=MONTHLY_CLASS_B_LIMIT - 1,
        )

        with self.assertRaises(MediaRequestBudgetExceeded):

            consume_request_budget(
                CLASS_B,
                units=2,
            )

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            MONTHLY_CLASS_B_LIMIT - 1,
        )

    def test_exhausted_category_does_not_block_other(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT,
        )

        result = consume_request_budget(CLASS_B)

        self.assertEqual(result["consumed"], 1)

    def test_invalid_categories_rejected(self):

        for category in ("OTHER", "", None, True):

            with self.subTest(category=category):

                with self.assertRaises(ValueError):

                    consume_request_budget(category)

        self.assertFalse(
            MediaRequestBudget.objects.exists()
        )

    def test_invalid_units_rejected(self):

        for units in (0, -1, 101, True, None, "1", 1.5):

            with self.subTest(units=units):

                with self.assertRaises(ValueError):

                    consume_request_budget(
                        CLASS_A,
                        units=units,
                    )

        self.assertFalse(
            MediaRequestBudget.objects.exists()
        )

    def test_atomic_context_is_rejected(self):

        with transaction.atomic():

            with self.assertRaises(RuntimeError):

                consume_request_budget(CLASS_A)

        self.assertFalse(
            MediaRequestBudget.objects.exists()
        )

    def test_month_boundary_preserves_previous_usage(self):

        november = datetime(
            2026, 11, 30, 23, 59, 59,
            tzinfo=UTC,
        )

        december = datetime(
            2026, 12, 1, 0, 0, 0,
            tzinfo=UTC,
        )

        with patch(
            f"{MODULE}.timezone.now",
            return_value=november,
        ):

            consume_request_budget(
                CLASS_A,
                units=5,
            )

        with patch(
            f"{MODULE}.timezone.now",
            return_value=december,
        ):

            result = consume_request_budget(CLASS_A)

            self.assertEqual(
                result["month"],
                date(2026, 12, 1),
            )

            self.assertEqual(
                result["consumed"],
                1,
            )

        previous = MediaRequestBudget.objects.get(
            month=date(2026, 11, 1)
        )

        self.assertEqual(previous.class_a_units, 5)

        self.assertEqual(
            MediaRequestBudget.objects.count(),
            2,
        )

    def test_failed_operation_does_not_refund_budget(self):

        consume_request_budget(
            CLASS_A,
            units=3,
        )

        try:

            raise RuntimeError(
                "Simulated uncertain remote operation."
            )

        except RuntimeError:

            pass

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            3,
        )
