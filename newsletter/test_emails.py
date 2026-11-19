
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from .emails import (
    NewsletterEmailError,
    send_verification_email,
    send_welcome_email,
)
from .models import NewsletterSubscriber


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="NetVibe <noreply@example.com>",
)
class NewsletterEmailTests(TestCase):

    def setUp(self):
        self.subscriber = NewsletterSubscriber.objects.create(
            email="developer@example.com",
        )

        self.verification_url = (
            "https://decode.example.com/"
            "newsletter/verify/test-token/"
        )

        self.unsubscribe_url = (
            "https://decode.example.com/"
            "newsletter/unsubscribe/test-token/"
        )

    def test_verification_email_is_sent(self):
        result = send_verification_email(
            subscriber=self.subscriber,
            verification_url=self.verification_url,
        )

        self.assertTrue(result)
        self.assertEqual(len(mail.outbox), 1)

    def test_verification_email_has_correct_recipient(self):
        send_verification_email(
            subscriber=self.subscriber,
            verification_url=self.verification_url,
        )

        self.assertEqual(
            mail.outbox[0].to,
            ["developer@example.com"],
        )

    def test_verification_email_contains_link(self):
        send_verification_email(
            subscriber=self.subscriber,
            verification_url=self.verification_url,
        )

        self.assertIn(
            self.verification_url,
            mail.outbox[0].body,
        )

    def test_verification_email_contains_html(self):
        send_verification_email(
            subscriber=self.subscriber,
            verification_url=self.verification_url,
        )

        self.assertEqual(
            len(mail.outbox[0].alternatives),
            1,
        )

    def test_expired_subscriber_cannot_receive_verification(self):
        NewsletterSubscriber.objects.filter(
            pk=self.subscriber.pk,
        ).update(
            verification_token_created_at=(
                timezone.now() - timedelta(days=2)
            )
        )

        self.subscriber.refresh_from_db()

        with self.assertRaises(NewsletterEmailError):
            send_verification_email(
                subscriber=self.subscriber,
                verification_url=self.verification_url,
            )

        self.assertEqual(len(mail.outbox), 0)

    def test_unverified_subscriber_cannot_receive_welcome(self):
        with self.assertRaises(NewsletterEmailError):
            send_welcome_email(
                subscriber=self.subscriber,
                unsubscribe_url=self.unsubscribe_url,
            )

    def test_welcome_email_is_sent_to_verified_subscriber(self):
        self.subscriber.activate()

        result = send_welcome_email(
            subscriber=self.subscriber,
            unsubscribe_url=self.unsubscribe_url,
        )

        self.assertTrue(result)
        self.assertEqual(len(mail.outbox), 1)

    def test_welcome_email_contains_unsubscribe_link(self):
        self.subscriber.activate()

        send_welcome_email(
            subscriber=self.subscriber,
            unsubscribe_url=self.unsubscribe_url,
        )

        self.assertIn(
            self.unsubscribe_url,
            mail.outbox[0].body,
        )

    def test_relative_verification_url_is_rejected(self):
        with self.assertRaises(ValueError):
            send_verification_email(
                subscriber=self.subscriber,
                verification_url="/newsletter/verify/token/",
            )

    def test_relative_unsubscribe_url_is_rejected(self):
        self.subscriber.activate()

        with self.assertRaises(ValueError):
            send_welcome_email(
                subscriber=self.subscriber,
                unsubscribe_url="/newsletter/unsubscribe/token/",
            )

    @patch("newsletter.emails.EmailMultiAlternatives.send")
    def test_email_backend_exception_is_handled(self, mock_send):
        mock_send.side_effect = RuntimeError(
            "Email backend unavailable"
        )

        with self.assertRaises(NewsletterEmailError):
            send_verification_email(
                subscriber=self.subscriber,
                verification_url=self.verification_url,
            )

    @patch("newsletter.emails.EmailMultiAlternatives.send")
    def test_zero_delivery_count_is_rejected(self, mock_send):
        mock_send.return_value = 0

        with self.assertRaises(NewsletterEmailError):
            send_verification_email(
                subscriber=self.subscriber,
                verification_url=self.verification_url,
            )
