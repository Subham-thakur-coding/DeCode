
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)


class NewsletterEmailOutboxModelTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email="outbox@example.com"
        )

    def create_job(
        self,
        key="verification-outbox-test",
        **kwargs,
    ):
        defaults = {
            "subscriber": self.subscriber,
            "kind": NewsletterEmailOutbox.Kind.VERIFICATION,
            "idempotency_key": key,
        }

        defaults.update(kwargs)

        return NewsletterEmailOutbox.objects.create(
            **defaults
        )

    def test_job_defaults_to_pending(self):
        job = self.create_job()

        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PENDING,
        )

        self.assertEqual(job.attempts, 0)
        self.assertEqual(job.max_attempts, 5)

    def test_pending_job_is_due(self):
        job = self.create_job(
            next_attempt_at=(
                timezone.now() - timedelta(seconds=10)
            )
        )

        self.assertTrue(job.is_due)

    def test_future_job_is_not_due(self):
        job = self.create_job(
            next_attempt_at=(
                timezone.now() + timedelta(hours=1)
            )
        )

        self.assertFalse(job.is_due)

    def test_processing_job_is_not_due(self):
        job = self.create_job(
            status=NewsletterEmailOutbox.Status.PROCESSING,
        )

        self.assertFalse(job.is_due)

    def test_sent_job_is_terminal(self):
        job = self.create_job(
            status=NewsletterEmailOutbox.Status.SENT,
            sent_at=timezone.now(),
        )

        self.assertTrue(job.is_terminal)
        self.assertFalse(job.is_due)

    def test_failed_job_is_terminal(self):
        job = self.create_job(
            status=NewsletterEmailOutbox.Status.FAILED,
            failed_at=timezone.now(),
        )

        self.assertTrue(job.is_terminal)
        self.assertFalse(job.is_due)

    def test_pending_job_is_not_terminal(self):
        job = self.create_job()

        self.assertFalse(job.is_terminal)

    def test_idempotency_key_must_be_unique(self):
        self.create_job(
            key="same-logical-email"
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_job(
                    key="same-logical-email"
                )

        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            1,
        )

    def test_subscriber_has_email_jobs(self):
        job = self.create_job()

        self.assertEqual(
            self.subscriber.email_jobs.count(),
            1,
        )

        self.assertEqual(
            self.subscriber.email_jobs.first().pk,
            job.pk,
        )

    def test_deleting_subscriber_deletes_jobs(self):
        self.create_job()

        self.subscriber.delete()

        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    def test_welcome_email_kind_is_supported(self):
        job = self.create_job(
            key="welcome-outbox-test",
            kind=NewsletterEmailOutbox.Kind.WELCOME,
        )

        self.assertEqual(
            job.kind,
            NewsletterEmailOutbox.Kind.WELCOME,
        )

    def test_attempt_limit_prevents_due_status(self):
        job = self.create_job(
            attempts=5,
            max_attempts=5,
            next_attempt_at=(
                timezone.now() - timedelta(seconds=10)
            ),
        )

        self.assertFalse(job.is_due)

    def test_job_string_does_not_include_email(self):
        job = self.create_job()

        self.assertNotIn(
            self.subscriber.email,
            str(job),
        )
