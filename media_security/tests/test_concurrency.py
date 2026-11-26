from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections
from django.test import TransactionTestCase

from media_security.models import (
    MediaQuotaLock,
    MediaReservation,
)
from media_security.policy import CHAT
from media_security.quotas import (
    MediaQuotaError,
    reserve_upload,
    storage_usage,
)
from media_security.validators import validate_upload


@skipUnless(
    connection.vendor == "postgresql",
    "PostgreSQL concurrency verification required.",
)
class PostgreSQLQuotaConcurrencyTests(
    TransactionTestCase
):

    def setUp(self):
        self.user_one = self.create_user(
            "concurrency-one@example.com"
        )

        self.user_two = self.create_user(
            "concurrency-two@example.com"
        )

        self.media = validate_upload(
            SimpleUploadedFile(
                "concurrency.txt",
                b"1234567890",
            ),
            CHAT,
        )

        self.assertTrue(
            connection.features.has_select_for_update
        )

    def create_user(self, email):
        User = get_user_model()

        identity = {
            User.USERNAME_FIELD: email,
        }

        if User.USERNAME_FIELD != "email":
            identity["email"] = email

        return User.objects.create_user(
            password="Test-Only-Password-123!",
            **identity,
        )

    def run_concurrent_uploads(self, owners):
        barrier = Barrier(len(owners))

        def worker(owner_id):
            try:
                User = get_user_model()

                owner = User.objects.get(
                    pk=owner_id
                )

                with connections[
                    "default"
                ].cursor() as cursor:
                    cursor.execute(
                        "SET lock_timeout = '10s'"
                    )
                    cursor.execute(
                        "SET statement_timeout = '20s'"
                    )

                barrier.wait(timeout=15)

                try:
                    reservation = reserve_upload(
                        owner,
                        CHAT,
                        self.media,
                    )

                    return (
                        "ACCEPTED",
                        str(reservation.pk),
                    )

                except MediaQuotaError as exc:
                    return (
                        "REJECTED",
                        str(exc),
                    )

            finally:
                connections.close_all()

        with ThreadPoolExecutor(
            max_workers=len(owners)
        ) as executor:

            futures = [
                executor.submit(worker, owner.pk)
                for owner in owners
            ]

            results = [
                future.result(timeout=40)
                for future in futures
            ]

        return results

    def assert_one_accepted(self, results):
        statuses = [
            result[0]
            for result in results
        ]

        self.assertEqual(
            statuses.count("ACCEPTED"),
            1,
            results,
        )

        self.assertEqual(
            statuses.count("REJECTED"),
            1,
            results,
        )

        self.assertEqual(
            MediaReservation.objects.count(),
            1,
        )

        self.assertEqual(
            storage_usage(),
            self.media.size,
        )

    def test_concurrent_global_quota(self):
        with patch(
            "media_security.quotas.MAX_TOTAL_STORAGE_BYTES",
            self.media.size,
        ):
            results = self.run_concurrent_uploads([
                self.user_one,
                self.user_two,
            ])

        self.assert_one_accepted(results)

        self.assertTrue(
            any(
                "Platform media storage is full"
                in result[1]
                for result in results
            )
        )

    def test_concurrent_user_quota(self):
        with patch(
            "media_security.quotas.MAX_USER_STORAGE_BYTES",
            self.media.size,
        ):
            results = self.run_concurrent_uploads([
                self.user_one,
                self.user_one,
            ])

        self.assert_one_accepted(results)

        self.assertTrue(
            any(
                "Your media storage quota is full"
                in result[1]
                for result in results
            )
        )

    def test_concurrent_minute_rate_limit(self):
        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_MINUTE",
            1,
        ):
            results = self.run_concurrent_uploads([
                self.user_one,
                self.user_one,
            ])

        self.assert_one_accepted(results)

        self.assertTrue(
            any(
                "Too many uploads"
                in result[1]
                for result in results
            )
        )

    def test_concurrent_daily_rate_limit(self):
        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_DAY",
            1,
        ):
            results = self.run_concurrent_uploads([
                self.user_one,
                self.user_one,
            ])

        self.assert_one_accepted(results)

        self.assertTrue(
            any(
                "daily upload limit"
                in result[1]
                for result in results
            )
        )

    def test_concurrent_first_lock_creation(self):
        self.assertFalse(
            MediaQuotaLock.objects.exists()
        )

        results = self.run_concurrent_uploads([
            self.user_one,
            self.user_two,
        ])

        self.assertEqual(
            [result[0] for result in results],
            ["ACCEPTED", "ACCEPTED"],
        )

        self.assertEqual(
            MediaQuotaLock.objects.count(),
            1,
        )

        self.assertEqual(
            MediaReservation.objects.count(),
            2,
        )

        self.assertEqual(
            storage_usage(),
            self.media.size * 2,
        )

    def test_concurrent_independent_users(self):
        with patch(
            "media_security.quotas.MAX_USER_STORAGE_BYTES",
            self.media.size,
        ):
            results = self.run_concurrent_uploads([
                self.user_one,
                self.user_two,
            ])

        self.assertEqual(
            [result[0] for result in results],
            ["ACCEPTED", "ACCEPTED"],
        )

        self.assertEqual(
            storage_usage(self.user_one),
            self.media.size,
        )

        self.assertEqual(
            storage_usage(self.user_two),
            self.media.size,
        )
