from unittest import skipUnless
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connection, connections
from django.db.models import PROTECT
from django.test import TransactionTestCase

from media_security.models import (
    MediaRequestBudget,
    MediaReservation,
)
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
)


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL row locking.",
)
class FinalMediaSafeguardTests(TransactionTestCase):

    def setUp(self):

        self.assertEqual(
            connection.vendor,
            "postgresql",
        )

    def run_concurrent(self, category, units, cleanup=False):

        barrier = Barrier(2)

        def worker():

            close_old_connections()

            try:

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET statement_timeout = 10000"
                    )

                barrier.wait(timeout=15)

                try:

                    consume_request_budget(
                        category,
                        units=units,
                        cleanup=cleanup,
                    )

                    return "accepted"

                except MediaRequestBudgetExceeded:

                    return "rejected"

            finally:

                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:

            futures = [
                executor.submit(worker)
                for _ in range(2)
            ]

            return sorted(
                future.result(timeout=30)
                for future in futures
            )

    def test_concurrent_upload_budget_exhaustion(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_a_units=MONTHLY_CLASS_A_LIMIT - 3,
        )

        self.assertEqual(
            self.run_concurrent(CLASS_A, 3),
            ["accepted", "rejected"],
        )

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            MONTHLY_CLASS_A_LIMIT,
        )

    def test_concurrent_signed_url_budget_exhaustion(self):

        limit = (
            MONTHLY_CLASS_B_LIMIT
            - CLASS_B_CLEANUP_RESERVE
        )

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=limit - 1,
        )

        self.assertEqual(
            self.run_concurrent(CLASS_B, 1),
            ["accepted", "rejected"],
        )

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            limit,
        )

    def test_concurrent_cleanup_budget_exhaustion(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=MONTHLY_CLASS_B_LIMIT - 3,
        )

        self.assertEqual(
            self.run_concurrent(
                CLASS_B,
                3,
                cleanup=True,
            ),
            ["accepted", "rejected"],
        )

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            MONTHLY_CLASS_B_LIMIT,
        )

    def test_concurrent_first_month_initialization(self):

        self.assertFalse(
            MediaRequestBudget.objects.exists()
        )

        self.assertEqual(
            self.run_concurrent(CLASS_A, 3),
            ["accepted", "accepted"],
        )

        self.assertEqual(
            MediaRequestBudget.objects.count(),
            1,
        )

        self.assertEqual(
            inspect_request_budget()["class_a_used"],
            6,
        )

    def test_reservation_owner_deletion_is_protected(self):

        field = MediaReservation._meta.get_field(
            "owner"
        )

        self.assertIs(
            field.remote_field.on_delete,
            PROTECT,
        )

    def test_chat_attachment_reservation_is_protected(self):

        from chat.models import MessageAttachment

        field = MessageAttachment._meta.get_field(
            "reservation"
        )

        self.assertIs(
            field.remote_field.on_delete,
            PROTECT,
        )

    def test_community_photo_reservation_is_protected(self):

        from community.models import PostPhoto

        field = PostPhoto._meta.get_field(
            "reservation"
        )

        self.assertIs(
            field.remote_field.on_delete,
            PROTECT,
        )
