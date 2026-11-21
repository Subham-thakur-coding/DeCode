
"""
PostgreSQL concurrency tests for durable storage deletion claims.

Tests verify that independent database connections cannot
simultaneously claim the same deletion task.

The tests use Django's isolated test database.

SQLite locking conflicts may make concurrency tests inconclusive.
PostgreSQL operational errors must fail rather than be skipped.

No physical files are deleted.
No Appwrite requests are performed.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import (
    OperationalError,
    close_old_connections,
    connections,
)
from django.test import TransactionTestCase
from django.utils import timezone

from workspace.services.storage_deletion import (
    claim_next_deletion_task,
    claim_specific_deletion_task,
)
from workspace.storage_deletion_models import StorageDeletionTask


class StorageDeletionConcurrencyTests(TransactionTestCase):

    def setUp(self):
        self.task = StorageDeletionTask.objects.create(
            storage_backend=(
                StorageDeletionTask.StorageBackend.LOCAL
            ),
            storage_identity="concurrency-test-only",
            file_name=(
                f"projects/tests/{uuid.uuid4().hex}.txt"
            ),
            status=StorageDeletionTask.Status.PENDING,
            attempts=0,
            next_attempt_at=(
                timezone.now() - timedelta(minutes=1)
            ),
        )

    @staticmethod
    def worker(barrier, *, task_id=None):
        """
        Start a fresh database connection in each thread.

        Both workers wait at a barrier before attempting
        to claim a deletion task.
        """

        close_old_connections()

        try:
            barrier.wait(timeout=10)

            if task_id is None:
                result = claim_next_deletion_task()
            else:
                result = claim_specific_deletion_task(
                    task_id=task_id,
                )

            if result is None:
                return ("no_claim", None)

            task, token = result

            return (
                "claimed",
                (task.pk, token),
            )

        except OperationalError as exc:
            return (
                "database_error",
                type(exc).__name__,
            )

        finally:
            connections.close_all()

    def assert_single_claim(self, results):
        """
        Require exactly one successful claim.

        SQLite operational locking conflicts are
        inconclusive and may be skipped.

        PostgreSQL database errors always fail.
        """

        claims = [
            value
            for status, value in results
            if status == "claimed"
        ]

        database_errors = [
            value
            for status, value in results
            if status == "database_error"
        ]

        self.assertLessEqual(
            len(claims),
            1,
            "Two workers claimed the same deletion task.",
        )

        self.task.refresh_from_db()

        if database_errors:
            if connections["default"].vendor == "sqlite":
                self.skipTest(
                    "SQLite concurrent locking prevented a "
                    "conclusive two-worker test. "
                    "PostgreSQL verification is required."
                )

            self.fail(
                "PostgreSQL concurrency test encountered "
                f"database errors: {database_errors}"
            )

        self.assertEqual(
            len(claims),
            1,
            "Expected exactly one successful claim.",
        )

        claimed_id, claimed_token = claims[0]

        self.assertEqual(
            claimed_id,
            self.task.pk,
        )

        self.assertEqual(
            self.task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

        self.assertEqual(
            self.task.attempts,
            1,
        )

        self.assertEqual(
            self.task.lease_token,
            claimed_token,
        )

        return claimed_token

    def test_two_workers_do_not_both_claim_same_task(self):
        """
        Existing general queue-claim concurrency test.
        """

        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    self.worker,
                    barrier,
                )
                for _ in range(2)
            ]

            results = [
                future.result(timeout=20)
                for future in futures
            ]

        self.assert_single_claim(results)

        self.assertIsNone(
            claim_next_deletion_task()
        )

    def test_two_workers_do_not_both_claim_specific_task(self):
        """
        Two simultaneous specific-task claims must not
        acquire separate valid leases.
        """

        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    self.worker,
                    barrier,
                    task_id=self.task.pk,
                )
                for _ in range(2)
            ]

            results = [
                future.result(timeout=20)
                for future in futures
            ]

        self.assert_single_claim(results)

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=self.task.pk,
            )
        )
