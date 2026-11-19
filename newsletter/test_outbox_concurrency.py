
"""
PostgreSQL concurrency tests for newsletter outbox jobs.

These tests intentionally use TransactionTestCase because
TestCase wraps each test in a transaction that can hide
real concurrent database behavior.

Run only against an isolated PostgreSQL test database.

Example:
    python manage.py test newsletter.test_outbox_concurrency -v 2
"""

import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .outbox import (
    LEASE_SECONDS,
    _finish_job,
    claim_outbox_job,
    recover_exhausted_outbox_jobs,
)


class NewsletterOutboxConcurrencyTests(TransactionTestCase):
    """
    Verify actual PostgreSQL concurrency using independent
    database connections in separate worker threads.
    """

    databases = {"default"}

    def setUp(self):
        super().setUp()

        if connection.vendor != "postgresql":
            self.skipTest(
                "These concurrency tests require PostgreSQL."
            )

        self.subscriber = NewsletterSubscriber.objects.create(
            email=f"concurrency-{uuid.uuid4().hex}@example.com",
        )

        self.job = NewsletterEmailOutbox.objects.create(
            subscriber=self.subscriber,
            kind=NewsletterEmailOutbox.Kind.VERIFICATION,
            idempotency_key=uuid.uuid4().hex,
        )

    def _refresh_job(self):
        self.job.refresh_from_db()
        return self.job

    def _run_simultaneous_claims(self, now):
        """
        Start two independent database connections and
        make both workers attempt to claim the same job.

        A barrier ensures both workers reach the claim
        operation before either proceeds.

        Returns the two ownership tokens, with None
        representing an unsuccessful claim.
        """
        barrier = Barrier(2, timeout=15)

        def worker():
            connections.close_all()

            try:
                barrier.wait()

                claimed = claim_outbox_job(
                    self.job.pk,
                    now=now,
                )

                if claimed is None:
                    return None

                return str(claimed.lock_token)

            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(worker)
                for _ in range(2)
            ]

            return [
                future.result(timeout=30)
                for future in futures
            ]

    def test_two_workers_cannot_claim_same_pending_job(self):
        """
        Exactly one worker should acquire a pending job.
        """
        now = timezone.now()

        results = self._run_simultaneous_claims(now)

        successful = [
            token
            for token in results
            if token is not None
        ]

        self.assertEqual(len(successful), 1)
        self.assertEqual(results.count(None), 1)

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(job.attempts, 1)
        self.assertEqual(
            str(job.lock_token),
            successful[0],
        )

    def test_two_workers_cannot_reclaim_same_expired_job(self):
        """
        An abandoned job must be reclaimed by at most
        one worker, even when two workers race.
        """
        now = timezone.now()

        expired_at = now - timedelta(
            seconds=LEASE_SECONDS + 30
        )

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            attempts=1,
            locked_at=expired_at,
            lock_token=uuid.uuid4(),
        )

        results = self._run_simultaneous_claims(now)

        successful = [
            token
            for token in results
            if token is not None
        ]

        self.assertEqual(len(successful), 1)
        self.assertEqual(results.count(None), 1)

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(job.attempts, 2)
        self.assertEqual(
            str(job.lock_token),
            successful[0],
        )

    def test_active_lease_cannot_be_stolen(self):
        """
        Two workers must both reject a job whose
        processing lease is still active.
        """
        now = timezone.now()
        original_token = uuid.uuid4()

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            attempts=1,
            locked_at=now,
            lock_token=original_token,
        )

        results = self._run_simultaneous_claims(now)

        self.assertEqual(results, [None, None])

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(job.attempts, 1)
        self.assertEqual(
            job.lock_token,
            original_token,
        )

    def test_previous_worker_cannot_complete_reclaimed_job(self):
        """
        Once a new worker owns the lease, an old worker
        cannot mark the job as sent.
        """
        first_claim = claim_outbox_job(
            self.job.pk
        )

        self.assertIsNotNone(first_claim)

        expired_at = timezone.now() - timedelta(
            seconds=LEASE_SECONDS + 30
        )

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            locked_at=expired_at,
        )

        second_claim = claim_outbox_job(
            self.job.pk,
            now=timezone.now(),
        )

        self.assertIsNotNone(second_claim)

        self.assertNotEqual(
            first_claim.lock_token,
            second_claim.lock_token,
        )

        old_worker_completed = _finish_job(
            first_claim,
            sent=True,
        )

        self.assertFalse(old_worker_completed)

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(
            job.lock_token,
            second_claim.lock_token,
        )
        self.assertEqual(job.attempts, 2)

        new_worker_completed = _finish_job(
            second_claim,
            sent=True,
        )

        self.assertTrue(new_worker_completed)

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.SENT,
        )
        self.assertIsNone(job.lock_token)
        self.assertIsNone(job.locked_at)
        self.assertIsNotNone(job.sent_at)

    def test_exhausted_abandoned_job_cannot_be_reclaimed(self):
        """
        A job that has exhausted its attempts must be
        finalized rather than claimed again.
        """
        now = timezone.now()

        expired_at = now - timedelta(
            seconds=LEASE_SECONDS + 30
        )

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            attempts=5,
            max_attempts=5,
            locked_at=expired_at,
            lock_token=uuid.uuid4(),
        )

        results = self._run_simultaneous_claims(now)

        self.assertEqual(results, [None, None])

        recovered = recover_exhausted_outbox_jobs(
            now=now
        )

        self.assertEqual(recovered, 1)

        job = self._refresh_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )
        self.assertEqual(job.attempts, 5)
        self.assertIsNone(job.lock_token)
        self.assertIsNone(job.locked_at)
        self.assertIsNotNone(job.failed_at)

        self.assertIsNone(
            claim_outbox_job(
                self.job.pk,
                now=now,
            )
        )
