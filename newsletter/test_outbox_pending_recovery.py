
"""
Tests for exhausted PENDING newsletter outbox recovery.

Run:
    python manage.py test newsletter.test_outbox_pending_recovery -v 2
"""

import uuid

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .outbox import (
    LEASE_SECONDS,
    claim_outbox_job,
    process_due_outbox_jobs,
    recover_exhausted_outbox_jobs,
)


class NewsletterPendingRecoveryTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email=f"pending-{uuid.uuid4().hex}@example.com",
        )

        self.job = NewsletterEmailOutbox.objects.create(
            subscriber=self.subscriber,
            kind=NewsletterEmailOutbox.Kind.VERIFICATION,
            idempotency_key=uuid.uuid4().hex,
        )

    def _set_job(self, **values):
        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(**values)

        self.job.refresh_from_db()

    def test_exhausted_pending_job_is_failed(self):
        now = timezone.now()

        self._set_job(
            status=NewsletterEmailOutbox.Status.PENDING,
            attempts=5,
            max_attempts=5,
        )

        recovered = recover_exhausted_outbox_jobs(
            now=now
        )

        self.assertEqual(recovered, 1)

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )
        self.assertIsNotNone(self.job.failed_at)
        self.assertIsNone(self.job.lock_token)
        self.assertIsNone(self.job.locked_at)

    def test_pending_recovery_is_idempotent(self):
        self._set_job(
            status=NewsletterEmailOutbox.Status.PENDING,
            attempts=5,
            max_attempts=5,
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            1,
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

    def test_non_exhausted_pending_job_is_preserved(self):
        self._set_job(
            status=NewsletterEmailOutbox.Status.PENDING,
            attempts=4,
            max_attempts=5,
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PENDING,
        )
        self.assertEqual(self.job.attempts, 4)

    def test_active_processing_lease_is_preserved(self):
        token = uuid.uuid4()

        self._set_job(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            attempts=5,
            max_attempts=5,
            locked_at=timezone.now(),
            lock_token=token,
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(self.job.lock_token, token)

    def test_exhausted_abandoned_processing_job_is_failed(self):
        expired_at = timezone.now() - timedelta(
            seconds=LEASE_SECONDS + 30
        )

        self._set_job(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            attempts=5,
            max_attempts=5,
            locked_at=expired_at,
            lock_token=uuid.uuid4(),
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            1,
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )

    def test_sent_job_is_preserved(self):
        self._set_job(
            status=NewsletterEmailOutbox.Status.SENT,
            attempts=5,
            max_attempts=5,
            sent_at=timezone.now(),
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.SENT,
        )

    def test_exhausted_pending_job_cannot_be_claimed(self):
        self._set_job(
            status=NewsletterEmailOutbox.Status.PENDING,
            attempts=5,
            max_attempts=5,
        )

        self.assertIsNone(
            claim_outbox_job(self.job.pk)
        )

    def test_batch_processing_recovers_pending_job(self):
        self._set_job(
            status=NewsletterEmailOutbox.Status.PENDING,
            attempts=5,
            max_attempts=5,
        )

        results = process_due_outbox_jobs(limit=10)

        self.assertEqual(results["recovered"], 1)
        self.assertEqual(results["sent"], 0)
        self.assertEqual(results["retry"], 0)

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )
