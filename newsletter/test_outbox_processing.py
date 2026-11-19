
import hashlib
import uuid

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from .emails import NewsletterEmailError
from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .outbox import (
    OutboxConfigurationError,
    claim_outbox_job,
    enqueue_newsletter_email,
    process_due_outbox_jobs,
    process_outbox_job,
)


@override_settings(
    DEBUG=True,
    NEWSLETTER_PUBLIC_BASE_URL="http://testserver",
)
class NewsletterOutboxProcessingTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email="worker@example.com"
        )

    def enqueue(self, kind=None):
        return enqueue_newsletter_email(
            self.subscriber,
            kind or NewsletterEmailOutbox.Kind.VERIFICATION,
        )

    def test_enqueue_creates_pending_job(self):
        job, created = self.enqueue()

        self.assertTrue(created)

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PENDING,
        )

    def test_enqueue_is_idempotent(self):
        first, first_created = self.enqueue()
        second, second_created = self.enqueue()

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.pk, second.pk)

    def test_claim_is_exclusive(self):
        job, _ = self.enqueue()

        first = claim_outbox_job(job.pk)
        second = claim_outbox_job(job.pk)

        self.assertIsNotNone(first)
        self.assertIsNone(second)

        first.refresh_from_db()

        self.assertEqual(first.attempts, 1)
        self.assertIsNotNone(first.lock_token)

    def test_future_job_cannot_be_claimed(self):
        job, _ = self.enqueue()

        job.next_attempt_at = (
            timezone.now() + timedelta(hours=1)
        )
        job.save(update_fields=["next_attempt_at"])

        self.assertIsNone(
            claim_outbox_job(job.pk)
        )

    def test_stale_processing_job_can_be_reclaimed(self):
        job, _ = self.enqueue()

        job.status = NewsletterEmailOutbox.Status.PROCESSING
        job.locked_at = (
            timezone.now() - timedelta(minutes=10)
        )
        job.lock_token = uuid.uuid4()
        job.save(
            update_fields=[
                "status",
                "locked_at",
                "lock_token",
            ]
        )

        reclaimed = claim_outbox_job(job.pk)

        self.assertIsNotNone(reclaimed)
        self.assertEqual(reclaimed.attempts, 1)

    @patch("newsletter.outbox.send_verification_email")
    def test_successful_job_is_marked_sent(self, mock_send):
        mock_send.return_value = True

        job, _ = self.enqueue()

        result = process_outbox_job(job.pk)

        job.refresh_from_db()

        self.assertEqual(result, "sent")

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.SENT,
        )

        self.assertIsNotNone(job.sent_at)
        self.assertIsNone(job.lock_token)

        mock_send.assert_called_once()

    @patch("newsletter.outbox.send_verification_email")
    def test_failure_schedules_retry(self, mock_send):
        mock_send.side_effect = NewsletterEmailError(
            "Simulated failure"
        )

        job, _ = self.enqueue()

        result = process_outbox_job(job.pk)

        job.refresh_from_db()

        self.assertEqual(result, "retry")

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PENDING,
        )

        self.assertEqual(job.attempts, 1)

        self.assertGreater(
            job.next_attempt_at,
            timezone.now(),
        )

    @patch("newsletter.outbox.send_verification_email")
    def test_max_attempts_marks_failed(self, mock_send):
        mock_send.side_effect = NewsletterEmailError(
            "Simulated failure"
        )

        job, _ = self.enqueue()

        job.attempts = 4
        job.save(update_fields=["attempts"])

        result = process_outbox_job(job.pk)

        job.refresh_from_db()

        self.assertEqual(result, "failed")

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.FAILED,
        )

        self.assertEqual(job.attempts, 5)

    @patch("newsletter.outbox.send_verification_email")
    def test_old_verification_job_is_not_sent(self, mock_send):
        job, _ = self.enqueue()

        self.subscriber.restart_verification()

        result = process_outbox_job(job.pk)

        job.refresh_from_db()

        self.assertEqual(result, "failed")
        mock_send.assert_not_called()

    @patch("newsletter.outbox.send_verification_email")
    def test_active_subscriber_verification_not_sent(
        self,
        mock_send,
    ):
        job, _ = self.enqueue()

        self.subscriber.activate()

        result = process_outbox_job(job.pk)

        self.assertEqual(result, "failed")
        mock_send.assert_not_called()

    @patch("newsletter.outbox.send_welcome_email")
    def test_welcome_job_can_be_sent(self, mock_send):
        self.subscriber.activate()

        job, _ = self.enqueue(
            NewsletterEmailOutbox.Kind.WELCOME
        )

        mock_send.return_value = True

        result = process_outbox_job(job.pk)

        self.assertEqual(result, "sent")
        mock_send.assert_called_once()

    @patch("newsletter.outbox.send_welcome_email")
    def test_unsubscribed_welcome_is_not_sent(
        self,
        mock_send,
    ):
        self.subscriber.activate()

        job, _ = self.enqueue(
            NewsletterEmailOutbox.Kind.WELCOME
        )

        self.subscriber.unsubscribe()

        result = process_outbox_job(job.pk)

        self.assertEqual(result, "failed")
        mock_send.assert_not_called()

    @patch("newsletter.outbox.send_verification_email")
    def test_batch_processes_due_jobs(self, mock_send):
        mock_send.return_value = True

        self.enqueue()

        results = process_due_outbox_jobs(limit=10)

        self.assertEqual(results["sent"], 1)
        self.assertEqual(results["retry"], 0)

    def test_batch_rejects_invalid_limit(self):
        for limit in (0, -1, 101, "10", True):
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
                    process_due_outbox_jobs(limit=limit)

    def test_sent_job_cannot_be_claimed_again(self):
        job, _ = self.enqueue()

        job.status = NewsletterEmailOutbox.Status.SENT
        job.sent_at = timezone.now()
        job.save(
            update_fields=["status", "sent_at"]
        )

        self.assertIsNone(
            claim_outbox_job(job.pk)
        )

    @override_settings(
        DEBUG=False,
        NEWSLETTER_PUBLIC_BASE_URL="http://example.com",
    )
    @patch("newsletter.outbox.send_verification_email")
    def test_production_rejects_http_origin(self, mock_send):
        job, _ = self.enqueue()

        result = process_outbox_job(job.pk)

        job.refresh_from_db()

        self.assertEqual(result, "retry")
        mock_send.assert_not_called()

    @override_settings(
        DEBUG=False,
        NEWSLETTER_PUBLIC_BASE_URL="https://example.com",
    )
    @patch("newsletter.outbox.send_verification_email")
    def test_production_accepts_https_origin(self, mock_send):
        mock_send.return_value = True

        job, _ = self.enqueue()

        result = process_outbox_job(job.pk)

        self.assertEqual(result, "sent")

        verification_url = (
            mock_send.call_args.kwargs["verification_url"]
        )

        self.assertTrue(
            verification_url.startswith(
                "https://example.com/"
            )
        )
