
import uuid

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .outbox import (
    _finish_job,
    claim_outbox_job,
    enqueue_newsletter_email,
    process_due_outbox_jobs,
    process_outbox_job,
    recover_exhausted_outbox_jobs,
)


@override_settings(
    DEBUG=True,
    NEWSLETTER_PUBLIC_BASE_URL="http://testserver",
)
class NewsletterOutboxRecoveryTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email="recovery-worker@example.com"
        )

        self.job, _ = enqueue_newsletter_email(
            self.subscriber,
            NewsletterEmailOutbox.Kind.VERIFICATION,
        )

    def make_abandoned(self, attempts=1):
        self.job.status = (
            NewsletterEmailOutbox.Status.PROCESSING
        )
        self.job.attempts = attempts
        self.job.locked_at = (
            timezone.now() - timedelta(minutes=10)
        )
        self.job.lock_token = uuid.uuid4()

        self.job.save(
            update_fields=[
                "status",
                "attempts",
                "locked_at",
                "lock_token",
            ]
        )

    def test_abandoned_job_can_be_reclaimed(self):
        self.make_abandoned(attempts=1)

        old_token = self.job.lock_token

        claimed = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.attempts, 2)
        self.assertNotEqual(
            claimed.lock_token,
            old_token,
        )

    def test_active_lease_cannot_be_reclaimed(self):
        claimed = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(claimed)

        second = claim_outbox_job(self.job.pk)

        self.assertIsNone(second)

    def test_exhausted_abandoned_job_is_failed(self):
        self.make_abandoned(attempts=5)

        recovered = recover_exhausted_outbox_jobs()

        self.job.refresh_from_db()

        self.assertEqual(recovered, 1)
        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )
        self.assertIsNotNone(self.job.failed_at)
        self.assertIsNone(self.job.lock_token)
        self.assertIsNone(self.job.locked_at)

    def test_recovery_is_idempotent(self):
        self.make_abandoned(attempts=5)

        first = recover_exhausted_outbox_jobs()
        second = recover_exhausted_outbox_jobs()

        self.assertEqual(first, 1)
        self.assertEqual(second, 0)

    def test_current_exhausted_lease_is_preserved(self):
        self.job.status = (
            NewsletterEmailOutbox.Status.PROCESSING
        )
        self.job.attempts = 5
        self.job.locked_at = timezone.now()
        self.job.lock_token = uuid.uuid4()

        self.job.save(
            update_fields=[
                "status",
                "attempts",
                "locked_at",
                "lock_token",
            ]
        )

        recovered = recover_exhausted_outbox_jobs()

        self.job.refresh_from_db()

        self.assertEqual(recovered, 0)
        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )

    def test_old_worker_cannot_mark_reclaimed_job_sent(self):
        first = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(first)

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            locked_at=(
                timezone.now() - timedelta(minutes=10)
            )
        )

        second = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(second)

        self.assertFalse(
            _finish_job(first, sent=True)
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(
            self.job.lock_token,
            second.lock_token,
        )

    def test_old_worker_cannot_schedule_retry(self):
        first = claim_outbox_job(self.job.pk)

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            locked_at=(
                timezone.now() - timedelta(minutes=10)
            )
        )

        second = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(second)

        self.assertFalse(
            _finish_job(first)
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )
        self.assertEqual(
            self.job.lock_token,
            second.lock_token,
        )

    def test_old_worker_cannot_fail_reclaimed_job(self):
        first = claim_outbox_job(self.job.pk)

        NewsletterEmailOutbox.objects.filter(
            pk=self.job.pk
        ).update(
            locked_at=(
                timezone.now() - timedelta(minutes=10)
            )
        )

        second = claim_outbox_job(self.job.pk)

        self.assertIsNotNone(second)

        self.assertFalse(
            _finish_job(first, obsolete=True)
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )

    @patch("newsletter.outbox.send_verification_email")
    def test_recovered_job_can_be_delivered(
        self,
        mock_send,
    ):
        mock_send.return_value = True

        self.make_abandoned(attempts=1)

        result = process_outbox_job(self.job.pk)

        self.job.refresh_from_db()

        self.assertEqual(result, "sent")
        self.assertEqual(self.job.attempts, 2)
        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.SENT,
        )

        mock_send.assert_called_once()

    @patch("newsletter.outbox.send_verification_email")
    def test_exhausted_abandoned_job_is_not_sent(
        self,
        mock_send,
    ):
        self.make_abandoned(attempts=5)

        results = process_due_outbox_jobs(limit=10)

        self.job.refresh_from_db()

        self.assertEqual(results["recovered"], 1)
        self.assertEqual(results["sent"], 0)
        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )

        mock_send.assert_not_called()

    @patch("newsletter.outbox.send_verification_email")
    def test_lost_ownership_does_not_report_sent(
        self,
        mock_send,
    ):
        def simulate_ownership_loss(**kwargs):
            NewsletterEmailOutbox.objects.filter(
                pk=self.job.pk
            ).update(
                lock_token=uuid.uuid4()
            )
            return True

        mock_send.side_effect = simulate_ownership_loss

        result = process_outbox_job(self.job.pk)

        self.assertEqual(result, "skipped")

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.PROCESSING,
        )

    @patch("newsletter.outbox.send_verification_email")
    def test_lost_ownership_on_failure_is_skipped(
        self,
        mock_send,
    ):
        def simulate_ownership_loss(**kwargs):
            NewsletterEmailOutbox.objects.filter(
                pk=self.job.pk
            ).update(
                lock_token=uuid.uuid4()
            )
            raise RuntimeError("Simulated delivery failure")

        mock_send.side_effect = simulate_ownership_loss

        result = process_outbox_job(self.job.pk)

        self.assertEqual(result, "skipped")

    def test_sent_job_is_not_recovered(self):
        self.job.status = (
            NewsletterEmailOutbox.Status.SENT
        )
        self.job.sent_at = timezone.now()

        self.job.save(
            update_fields=["status", "sent_at"]
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

    def test_failed_job_is_not_recovered(self):
        self.job.status = (
            NewsletterEmailOutbox.Status.FAILED
        )
        self.job.failed_at = timezone.now()

        self.job.save(
            update_fields=["status", "failed_at"]
        )

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            0,
        )

    def test_recovery_finalizes_exhausted_pending_job(self):
        """
        A PENDING job with no attempts remaining must
        become FAILED instead of remaining indefinitely
        in the queue.
        """
        self.job.attempts = 5
        self.job.save(update_fields=["attempts"])

        self.assertEqual(
            recover_exhausted_outbox_jobs(),
            1,
        )

        self.job.refresh_from_db()

        self.assertEqual(
            self.job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )
        self.assertEqual(self.job.attempts, 5)
        self.assertIsNotNone(self.job.failed_at)
        self.assertIsNone(self.job.lock_token)
        self.assertIsNone(self.job.locked_at)
