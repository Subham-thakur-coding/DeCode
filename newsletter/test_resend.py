
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import NewsletterSubscriber
from .services import (
    prepare_verification_resend,
    register_subscription,
    verify_subscription,
)


@override_settings(
    NEWSLETTER_VERIFICATION_TIMEOUT=86400,
)
class NewsletterResendTests(TestCase):

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_pending_subscriber_can_request_resend(self):
        subscriber, _ = register_subscription(
            "pending@example.com"
        )

        old_token = subscriber.verification_token

        result, should_send = prepare_verification_resend(
            "pending@example.com"
        )

        self.assertTrue(should_send)
        self.assertIsNotNone(result)

        result.refresh_from_db()

        self.assertEqual(
            result.status,
            NewsletterSubscriber.Status.PENDING,
        )

        self.assertNotEqual(
            result.verification_token,
            old_token,
        )

        self.assertTrue(
            result.is_verification_token_valid
        )

    def test_resend_normalizes_email(self):
        subscriber, _ = register_subscription(
            "developer@example.com"
        )

        result, should_send = prepare_verification_resend(
            "  DEVELOPER@EXAMPLE.COM  "
        )

        self.assertTrue(should_send)

        self.assertEqual(
            result.pk,
            subscriber.pk,
        )

    def test_resend_respects_cooldown(self):
        subscriber, _ = register_subscription(
            "cooldown@example.com"
        )

        first, first_allowed = prepare_verification_resend(
            "cooldown@example.com"
        )

        first_token = first.verification_token

        second, second_allowed = prepare_verification_resend(
            "cooldown@example.com"
        )

        self.assertTrue(first_allowed)
        self.assertFalse(second_allowed)
        self.assertIsNone(second)

        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.verification_token,
            first_token,
        )

    def test_resend_rejects_unknown_address(self):
        result, should_send = prepare_verification_resend(
            "unknown@example.com"
        )

        self.assertIsNone(result)
        self.assertFalse(should_send)

    def test_resend_does_not_change_active_subscription(self):
        subscriber, _ = register_subscription(
            "active@example.com"
        )

        subscriber.activate()

        original_token = subscriber.verification_token

        result, should_send = prepare_verification_resend(
            "active@example.com"
        )

        self.assertIsNone(result)
        self.assertFalse(should_send)

        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.ACTIVE,
        )

        self.assertEqual(
            subscriber.verification_token,
            original_token,
        )

    def test_resend_does_not_reactivate_unsubscribed(self):
        subscriber, _ = register_subscription(
            "unsubscribed@example.com"
        )

        subscriber.activate()
        subscriber.unsubscribe()

        result, should_send = prepare_verification_resend(
            "unsubscribed@example.com"
        )

        self.assertIsNone(result)
        self.assertFalse(should_send)

        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )

    def test_expired_token_can_be_replaced(self):
        subscriber, _ = register_subscription(
            "expired@example.com"
        )

        old_token = subscriber.verification_token

        NewsletterSubscriber.objects.filter(
            pk=subscriber.pk
        ).update(
            verification_token_created_at=(
                timezone.now() - timedelta(hours=25)
            )
        )

        result, should_send = prepare_verification_resend(
            "expired@example.com"
        )

        self.assertTrue(should_send)

        self.assertNotEqual(
            result.verification_token,
            old_token,
        )

        self.assertTrue(
            result.is_verification_token_valid
        )

    def test_old_token_cannot_verify_after_resend(self):
        subscriber, _ = register_subscription(
            "rotate@example.com"
        )

        old_token = subscriber.verification_token

        result, should_send = prepare_verification_resend(
            "rotate@example.com"
        )

        self.assertTrue(should_send)

        from .services import InvalidNewsletterToken

        with self.assertRaises(InvalidNewsletterToken):
            verify_subscription(old_token)

        verified = verify_subscription(
            result.verification_token
        )

        self.assertTrue(verified.is_verified)

    def test_resend_does_not_create_new_subscriber(self):
        prepare_verification_resend(
            "not-registered@example.com"
        )

        self.assertFalse(
            NewsletterSubscriber.objects.filter(
                email="not-registered@example.com"
            ).exists()
        )
