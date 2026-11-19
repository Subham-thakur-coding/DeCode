
import uuid
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from .models import NewsletterSubscriber


@override_settings(
    NEWSLETTER_VERIFICATION_TIMEOUT=86400,
)
class NewsletterVerificationTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email="verification@example.com",
        )

    def test_new_token_has_creation_timestamp(self):
        self.assertIsNotNone(
            self.subscriber.verification_token_created_at
        )

    def test_new_pending_token_is_valid(self):
        self.assertTrue(
            self.subscriber.is_verification_token_valid
        )

    def test_token_expires_after_24_hours(self):
        old_timestamp = timezone.now() - timedelta(
            hours=25
        )

        NewsletterSubscriber.objects.filter(
            pk=self.subscriber.pk
        ).update(
            verification_token_created_at=old_timestamp
        )

        self.subscriber.refresh_from_db()

        self.assertFalse(
            self.subscriber.is_verification_token_valid
        )

    def test_token_is_valid_before_expiration(self):
        timestamp = timezone.now() - timedelta(
            hours=23
        )

        NewsletterSubscriber.objects.filter(
            pk=self.subscriber.pk
        ).update(
            verification_token_created_at=timestamp
        )

        self.subscriber.refresh_from_db()

        self.assertTrue(
            self.subscriber.is_verification_token_valid
        )

    def test_active_subscription_cannot_verify_again(self):
        self.subscriber.activate()

        self.assertFalse(
            self.subscriber.is_verification_token_valid
        )

    def test_unsubscribed_subscription_cannot_verify(self):
        self.subscriber.activate()
        self.subscriber.unsubscribe()

        self.assertFalse(
            self.subscriber.is_verification_token_valid
        )

    def test_restart_verification_rotates_token(self):
        previous_token = self.subscriber.verification_token

        self.subscriber.restart_verification()

        self.assertNotEqual(
            self.subscriber.verification_token,
            previous_token,
        )

        self.assertTrue(
            self.subscriber.is_verification_token_valid
        )

    def test_activation_rotates_verification_token(self):
        previous_token = self.subscriber.verification_token

        self.subscriber.activate()

        self.assertNotEqual(
            self.subscriber.verification_token,
            previous_token,
        )

    def test_token_expiration_timestamp(self):
        expected = (
            self.subscriber.verification_token_created_at
            + timedelta(hours=24)
        )

        self.assertEqual(
            self.subscriber.verification_token_expires_at,
            expected,
        )

    def test_token_is_uuid(self):
        self.assertIsInstance(
            self.subscriber.verification_token,
            uuid.UUID,
        )
