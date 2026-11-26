from types import SimpleNamespace
from unittest.mock import patch

from django.db import DatabaseError, transaction
from django.test import TransactionTestCase

from community.gif_rate_limits import (
    GLOBAL_KEY,
    GLOBAL_REQUEST_LIMIT,
    USER_REQUEST_LIMIT,
    GifRateLimitExceeded,
    consume_request_budget,
)
from community.klipy import KlipyUnavailable
from community.models import GifRateCounter


class GifRateLimitTests(TransactionTestCase):

    def setUp(self):

        self.user = SimpleNamespace(
            pk=1001,
            is_authenticated=True,
            is_active=True,
        )

        self.other = SimpleNamespace(
            pk=1002,
            is_authenticated=True,
            is_active=True,
        )

        self.clock = patch(
            "community.gif_rate_limits.time.time",
            return_value=360000,
        )

        self.mock_time = self.clock.start()
        self.addCleanup(self.clock.stop)

    def global_counter(self):

        return GifRateCounter.objects.get(
            pk=GLOBAL_KEY
        )

    def user_counter(self, user=None):

        user = user or self.user

        return GifRateCounter.objects.get(
            pk=f"klipy:user:{user.pk}"
        )

    def test_first_request_consumes_both_counters(self):

        consume_request_budget(self.user)

        self.assertEqual(
            self.global_counter().count,
            1,
        )

        self.assertEqual(
            self.user_counter().count,
            1,
        )

    def test_user_limit_is_enforced(self):

        for _ in range(USER_REQUEST_LIMIT):
            consume_request_budget(self.user)

        with self.assertRaises(GifRateLimitExceeded):
            consume_request_budget(self.user)

        self.assertEqual(
            self.user_counter().count,
            USER_REQUEST_LIMIT,
        )

        self.assertEqual(
            self.global_counter().count,
            USER_REQUEST_LIMIT,
        )

    def test_global_limit_is_enforced(self):

        GifRateCounter.objects.create(
            key=GLOBAL_KEY,
            window=100,
            count=GLOBAL_REQUEST_LIMIT,
        )

        with self.assertRaises(GifRateLimitExceeded):
            consume_request_budget(self.user)

        self.assertEqual(
            self.global_counter().count,
            GLOBAL_REQUEST_LIMIT,
        )

        self.assertFalse(
            GifRateCounter.objects.filter(
                pk="klipy:user:1001"
            ).exists()
        )

    def test_users_have_independent_minute_limits(self):

        for _ in range(USER_REQUEST_LIMIT):
            consume_request_budget(self.user)

        consume_request_budget(self.other)

        self.assertEqual(
            self.user_counter(self.other).count,
            1,
        )

        self.assertEqual(
            self.global_counter().count,
            USER_REQUEST_LIMIT + 1,
        )

    def test_minute_rollover_resets_user_only(self):

        consume_request_budget(self.user)

        self.mock_time.return_value = 360060

        consume_request_budget(self.user)

        self.assertEqual(
            self.user_counter().count,
            1,
        )

        self.assertEqual(
            self.global_counter().count,
            2,
        )

    def test_hour_rollover_resets_both_counters(self):

        consume_request_budget(self.user)

        self.mock_time.return_value = 363600

        consume_request_budget(self.user)

        self.assertEqual(
            self.user_counter().count,
            1,
        )

        self.assertEqual(
            self.global_counter().count,
            1,
        )

    def test_counter_rows_are_reused(self):

        for minute in range(10):

            self.mock_time.return_value = (
                360000 + minute * 60
            )

            consume_request_budget(self.user)

        self.assertEqual(
            GifRateCounter.objects.count(),
            2,
        )

    def test_database_failure_is_fail_closed(self):

        with patch(
            "community.gif_rate_limits.get_locked_counter",
            side_effect=DatabaseError("Simulated failure"),
        ):

            with self.assertRaises(KlipyUnavailable):
                consume_request_budget(self.user)

        self.assertEqual(
            GifRateCounter.objects.count(),
            0,
        )

    def test_partial_counter_update_is_rolled_back(self):

        consume_request_budget(self.user)

        original_save = GifRateCounter.save

        def failing_save(instance, *args, **kwargs):

            if instance.pk == "klipy:user:1001":
                raise DatabaseError("Simulated failure")

            return original_save(
                instance,
                *args,
                **kwargs,
            )

        with patch.object(
            GifRateCounter,
            "save",
            failing_save,
        ):

            with self.assertRaises(KlipyUnavailable):
                consume_request_budget(self.user)

        self.assertEqual(
            self.global_counter().count,
            1,
        )

        self.assertEqual(
            self.user_counter().count,
            1,
        )

    def test_inactive_user_is_rejected(self):

        self.user.is_active = False

        with self.assertRaises(KlipyUnavailable):
            consume_request_budget(self.user)

        self.assertEqual(
            GifRateCounter.objects.count(),
            0,
        )

    def test_anonymous_user_is_rejected(self):

        self.user.is_authenticated = False

        with self.assertRaises(KlipyUnavailable):
            consume_request_budget(self.user)

        self.assertEqual(
            GifRateCounter.objects.count(),
            0,
        )

    def test_outer_transaction_is_rejected(self):

        with transaction.atomic():

            with self.assertRaises(KlipyUnavailable):
                consume_request_budget(self.user)

        self.assertEqual(
            GifRateCounter.objects.count(),
            0,
        )

    def test_backward_clock_does_not_reset_budget(self):

        consume_request_budget(self.user)

        self.mock_time.return_value = 359940

        with self.assertRaises(KlipyUnavailable):
            consume_request_budget(self.user)

        self.assertEqual(
            self.global_counter().count,
            1,
        )

        self.assertEqual(
            self.user_counter().count,
            1,
        )
