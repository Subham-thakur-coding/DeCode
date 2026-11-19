
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .emails import NewsletterEmailError
from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)
from .services import (
    resend_verification_with_delivery,
    verify_subscription,
)


@override_settings(DEBUG=True)
class NewsletterDeliveryRecoveryTests(TestCase):

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def create_pending(self, email="recovery@example.com"):
        return NewsletterSubscriber.objects.create(
            email=email
        )

    def test_successful_delivery_rotates_token(self):
        subscriber = self.create_pending()
        old_token = subscriber.verification_token
        delivered = []

        def send_callback(updated_subscriber):
            delivered.append(
                updated_subscriber.verification_token
            )

        result, sent = resend_verification_with_delivery(
            subscriber.email,
            send_callback,
        )

        subscriber.refresh_from_db()

        self.assertTrue(sent)
        self.assertEqual(result.pk, subscriber.pk)
        self.assertNotEqual(
            subscriber.verification_token,
            old_token,
        )
        self.assertEqual(
            delivered,
            [subscriber.verification_token],
        )

    def test_failed_delivery_restores_previous_token(self):
        subscriber = self.create_pending()
        old_token = subscriber.verification_token
        old_timestamp = (
            subscriber.verification_token_created_at
        )

        def failing_callback(updated_subscriber):
            raise NewsletterEmailError(
                "Simulated delivery failure"
            )

        with self.assertRaises(NewsletterEmailError):
            resend_verification_with_delivery(
                subscriber.email,
                failing_callback,
            )

        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.verification_token,
            old_token,
        )
        self.assertEqual(
            subscriber.verification_token_created_at,
            old_timestamp,
        )
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )

    def test_previous_link_works_after_failed_delivery(self):
        subscriber = self.create_pending()
        old_token = subscriber.verification_token

        def failing_callback(updated_subscriber):
            raise NewsletterEmailError(
                "Simulated delivery failure"
            )

        with self.assertRaises(NewsletterEmailError):
            resend_verification_with_delivery(
                subscriber.email,
                failing_callback,
            )

        verified = verify_subscription(old_token)
        self.assertTrue(verified.is_verified)

    def test_failure_preserves_resend_cooldown(self):
        subscriber = self.create_pending()
        attempts = []

        def failing_callback(updated_subscriber):
            attempts.append(1)
            raise NewsletterEmailError(
                "Simulated delivery failure"
            )

        with self.assertRaises(NewsletterEmailError):
            resend_verification_with_delivery(
                subscriber.email,
                failing_callback,
            )

        result, sent = resend_verification_with_delivery(
            subscriber.email,
            failing_callback,
        )

        self.assertIsNone(result)
        self.assertFalse(sent)
        self.assertEqual(len(attempts), 1)

    def test_unknown_address_does_not_send(self):
        attempts = []

        def callback(subscriber):
            attempts.append(1)

        result, sent = resend_verification_with_delivery(
            "unknown@example.com",
            callback,
        )

        self.assertIsNone(result)
        self.assertFalse(sent)
        self.assertEqual(attempts, [])

    def test_active_subscriber_does_not_send(self):
        subscriber = self.create_pending()
        subscriber.activate()
        attempts = []

        def callback(updated_subscriber):
            attempts.append(1)

        result, sent = resend_verification_with_delivery(
            subscriber.email,
            callback,
        )

        self.assertIsNone(result)
        self.assertFalse(sent)
        self.assertEqual(attempts, [])

    def test_unsubscribed_subscriber_does_not_send(self):
        subscriber = self.create_pending()
        subscriber.activate()
        subscriber.unsubscribe()
        attempts = []

        def callback(updated_subscriber):
            attempts.append(1)

        result, sent = resend_verification_with_delivery(
            subscriber.email,
            callback,
        )

        self.assertIsNone(result)
        self.assertFalse(sent)
        self.assertEqual(attempts, [])

    def test_invalid_callback_is_rejected(self):
        with self.assertRaises(TypeError):
            resend_verification_with_delivery(
                "recovery@example.com",
                None,
            )

    @patch(
        "newsletter.workflows.enqueue_newsletter_email",
        side_effect=RuntimeError("Queue unavailable"),
    )
    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_http_enqueue_failure_preserves_token(
        self,
        mock_rate_limited,
        mock_enqueue,
    ):
        subscriber = self.create_pending(
            "http-recovery@example.com"
        )
        old_token = subscriber.verification_token

        response = self.client.post(
            reverse("newsletter:resend"),
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.verification_token,
            old_token,
        )
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_http_success_rotates_token_and_queues(
        self,
        mock_rate_limited,
    ):
        subscriber = self.create_pending(
            "http-success@example.com"
        )
        old_token = subscriber.verification_token

        response = self.client.post(
            reverse("newsletter:resend"),
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(
            subscriber.verification_token,
            old_token,
        )

        self.assertEqual(
            NewsletterEmailOutbox.objects.filter(
                subscriber=subscriber,
                kind=NewsletterEmailOutbox.Kind.VERIFICATION,
                status=NewsletterEmailOutbox.Status.PENDING,
            ).count(),
            1,
        )
