
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import NewsletterSubscriber
from .services import (
    InvalidNewsletterToken,
    normalize_subscriber_email,
    register_subscription,
    unsubscribe_subscription,
    verify_subscription,
)


@override_settings(
    NEWSLETTER_VERIFICATION_TIMEOUT=86400,
)
class NewsletterServiceTests(TestCase):

    def test_normalize_valid_email(self):
        result = normalize_subscriber_email(
            "  Developer@Example.COM  "
        )

        self.assertEqual(
            result,
            "developer@example.com",
        )

    def test_reject_invalid_email(self):
        with self.assertRaises(ValidationError):
            normalize_subscriber_email("invalid-email")

    def test_register_new_subscriber(self):
        subscriber, should_send = register_subscription(
            "new@example.com"
        )

        self.assertTrue(should_send)

        self.assertEqual(
            subscriber.email,
            "new@example.com",
        )

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )

    def test_registration_normalizes_email(self):
        subscriber, should_send = register_subscription(
            "  NEW@Example.COM  "
        )

        self.assertTrue(should_send)
        self.assertEqual(
            subscriber.email,
            "new@example.com",
        )

    def test_duplicate_pending_registration(self):
        original, _ = register_subscription(
            "pending@example.com"
        )

        original_token = original.verification_token

        duplicate, should_send = register_subscription(
            "PENDING@EXAMPLE.COM"
        )

        self.assertFalse(should_send)

        self.assertEqual(
            original.pk,
            duplicate.pk,
        )

        self.assertEqual(
            duplicate.verification_token,
            original_token,
        )

        self.assertEqual(
            NewsletterSubscriber.objects.filter(
                email="pending@example.com"
            ).count(),
            1,
        )

    def test_active_subscription_is_not_restarted(self):
        subscriber, _ = register_subscription(
            "active@example.com"
        )

        subscriber.activate()

        original_token = subscriber.verification_token

        existing, should_send = register_subscription(
            "active@example.com"
        )

        self.assertFalse(should_send)

        self.assertEqual(
            existing.status,
            NewsletterSubscriber.Status.ACTIVE,
        )

        self.assertEqual(
            existing.verification_token,
            original_token,
        )

    def test_unsubscribed_subscription_is_not_reactivated(self):
        subscriber, _ = register_subscription(
            "unsubscribed@example.com"
        )

        subscriber.activate()
        subscriber.unsubscribe()

        existing, should_send = register_subscription(
            "unsubscribed@example.com"
        )

        self.assertFalse(should_send)

        self.assertEqual(
            existing.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )

    def test_verify_valid_subscription(self):
        subscriber, _ = register_subscription(
            "verify@example.com"
        )

        token = subscriber.verification_token

        verified = verify_subscription(token)

        self.assertEqual(
            verified.status,
            NewsletterSubscriber.Status.ACTIVE,
        )

        self.assertTrue(verified.is_verified)

        self.assertIsNotNone(
            verified.verified_at
        )

    def test_verify_accepts_uuid_string(self):
        subscriber, _ = register_subscription(
            "uuidstring@example.com"
        )

        verified = verify_subscription(
            str(subscriber.verification_token)
        )

        self.assertTrue(verified.is_verified)

    def test_verification_token_cannot_be_reused(self):
        subscriber, _ = register_subscription(
            "replay@example.com"
        )

        token = subscriber.verification_token

        verify_subscription(token)

        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription(token)

    def test_expired_verification_token_is_rejected(self):
        subscriber, _ = register_subscription(
            "expired@example.com"
        )

        NewsletterSubscriber.objects.filter(
            pk=subscriber.pk
        ).update(
            verification_token_created_at=(
                timezone.now() - timedelta(hours=25)
            )
        )

        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription(
                subscriber.verification_token
            )

        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )

    def test_random_verification_token_is_rejected(self):
        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription(uuid.uuid4())

    def test_malformed_verification_token_is_rejected(self):
        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription("invalid-token")

    def test_unsubscribed_user_cannot_verify(self):
        subscriber, _ = register_subscription(
            "old@example.com"
        )

        token = subscriber.verification_token

        subscriber.activate()
        subscriber.unsubscribe()

        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription(token)

    def test_unsubscribe_active_subscriber(self):
        subscriber, _ = register_subscription(
            "leave@example.com"
        )

        subscriber.activate()

        token = subscriber.unsubscribe_token

        result = unsubscribe_subscription(token)

        self.assertEqual(
            result.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )

        self.assertIsNotNone(
            result.unsubscribed_at
        )

        self.assertFalse(result.is_verified)

    def test_unsubscribe_token_cannot_be_reused(self):
        subscriber, _ = register_subscription(
            "leave-once@example.com"
        )

        subscriber.activate()

        token = subscriber.unsubscribe_token

        unsubscribe_subscription(token)

        with self.assertRaises(InvalidNewsletterToken):
            unsubscribe_subscription(token)

    def test_pending_subscriber_cannot_unsubscribe(self):
        subscriber, _ = register_subscription(
            "pending-leave@example.com"
        )

        with self.assertRaises(InvalidNewsletterToken):
            unsubscribe_subscription(
                subscriber.unsubscribe_token
            )

    def test_random_unsubscribe_token_is_rejected(self):
        with self.assertRaises(InvalidNewsletterToken):
            unsubscribe_subscription(uuid.uuid4())

    def test_malformed_unsubscribe_token_is_rejected(self):
        with self.assertRaises(InvalidNewsletterToken):
            unsubscribe_subscription("bad-token")

    def test_verification_token_rotates_on_activation(self):
        subscriber, _ = register_subscription(
            "rotate@example.com"
        )

        old_token = subscriber.verification_token

        verify_subscription(old_token)

        subscriber.refresh_from_db()

        self.assertNotEqual(
            subscriber.verification_token,
            old_token,
        )
