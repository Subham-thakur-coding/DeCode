from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections
from django.test import TransactionTestCase

from community.gif_rate_limits import (
    GLOBAL_KEY,
    GLOBAL_REQUEST_LIMIT,
    USER_REQUEST_LIMIT,
    GifRateLimitExceeded,
    consume_request_budget,
)
from community.models import GifRateCounter


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL row locking.",
)
class GifRateConcurrencyTests(TransactionTestCase):

    def setUp(self):

        self.clock = patch(
            "community.gif_rate_limits.time.time",
            return_value=360000,
        )

        self.clock.start()
        self.addCleanup(self.clock.stop)

    def user(self, pk):

        return SimpleNamespace(
            pk=pk,
            is_authenticated=True,
            is_active=True,
        )

    def run_concurrent(self, user_ids):

        barrier = Barrier(len(user_ids))

        def worker(pk):

            try:

                with connections["default"].cursor() as cursor:

                    cursor.execute(
                        "SET lock_timeout = '10s'"
                    )

                    cursor.execute(
                        "SET statement_timeout = '20s'"
                    )

                barrier.wait(timeout=10)

                try:

                    consume_request_budget(
                        self.user(pk)
                    )

                    return "accepted"

                except GifRateLimitExceeded:

                    return "rejected"

            finally:

                connections.close_all()

        with ThreadPoolExecutor(
            max_workers=len(user_ids)
        ) as executor:

            futures = [
                executor.submit(worker, pk)
                for pk in user_ids
            ]

            return [
                future.result(timeout=30)
                for future in futures
            ]

    def test_concurrent_user_limit_cannot_be_exceeded(self):

        for _ in range(USER_REQUEST_LIMIT - 1):

            consume_request_budget(
                self.user(1001)
            )

        results = self.run_concurrent(
            [1001, 1001]
        )

        self.assertCountEqual(
            results,
            ["accepted", "rejected"],
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk="klipy:user:1001"
            ).count,
            USER_REQUEST_LIMIT,
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk=GLOBAL_KEY
            ).count,
            USER_REQUEST_LIMIT,
        )

    def test_concurrent_global_limit_cannot_be_exceeded(self):

        GifRateCounter.objects.create(
            key=GLOBAL_KEY,
            window=100,
            count=GLOBAL_REQUEST_LIMIT - 1,
        )

        results = self.run_concurrent(
            [1001, 1002]
        )

        self.assertCountEqual(
            results,
            ["accepted", "rejected"],
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk=GLOBAL_KEY
            ).count,
            GLOBAL_REQUEST_LIMIT,
        )

        self.assertEqual(
            GifRateCounter.objects.exclude(
                pk=GLOBAL_KEY
            ).count(),
            1,
        )

    def test_concurrent_first_requests_initialize_once(self):

        results = self.run_concurrent(
            [1001, 1001]
        )

        self.assertEqual(
            results,
            ["accepted", "accepted"],
        )

        self.assertEqual(
            GifRateCounter.objects.count(),
            2,
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk=GLOBAL_KEY
            ).count,
            2,
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk="klipy:user:1001"
            ).count,
            2,
        )

    def test_concurrent_independent_users_share_global_budget(self):

        results = self.run_concurrent(
            [1001, 1002, 1003, 1004]
        )

        self.assertEqual(
            results,
            ["accepted"] * 4,
        )

        self.assertEqual(
            GifRateCounter.objects.count(),
            5,
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk=GLOBAL_KEY
            ).count,
            4,
        )

        for pk in (1001, 1002, 1003, 1004):

            self.assertEqual(
                GifRateCounter.objects.get(
                    pk=f"klipy:user:{pk}"
                ).count,
                1,
            )
