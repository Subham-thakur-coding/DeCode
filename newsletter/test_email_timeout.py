
"""
Tests for newsletter email timeout configuration.

Run:
    python manage.py test newsletter.test_email_timeout -v 2
"""

from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from .emails import (
    NewsletterEmailError,
    _email_timeout,
    _send_newsletter_email,
)


class NewsletterEmailTimeoutTests(SimpleTestCase):
    """Validate newsletter email timeout configuration."""

    def test_default_timeout(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=30
        ):
            self.assertEqual(_email_timeout(), 30.0)

    def test_custom_timeout(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=45
        ):
            self.assertEqual(_email_timeout(), 45.0)

    def test_numeric_string_timeout(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT="12.5"
        ):
            self.assertEqual(_email_timeout(), 12.5)

    def test_maximum_timeout(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=120
        ):
            self.assertEqual(_email_timeout(), 120.0)

    def test_zero_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=0
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_negative_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=-1
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_excessive_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=121
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_non_numeric_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT="invalid"
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_boolean_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=True
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_nan_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=float("nan")
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    def test_infinite_timeout_rejected(self):
        with override_settings(
            NEWSLETTER_EMAIL_TIMEOUT=float("inf")
        ):
            with self.assertRaises(
                ImproperlyConfigured
            ):
                _email_timeout()

    @override_settings(
        NEWSLETTER_EMAIL_TIMEOUT=25,
        DEFAULT_FROM_EMAIL="NetVibe <noreply@example.com>",
    )
    @patch("newsletter.emails.EmailMultiAlternatives")
    @patch("newsletter.emails.get_connection")
    def test_timeout_passed_to_email_connection(
        self,
        mock_get_connection,
        mock_email_class,
    ):
        mock_message = mock_email_class.return_value
        mock_message.send.return_value = 1

        result = _send_newsletter_email(
            subject="Test newsletter",
            recipient="subscriber@example.com",
            text_body="Plain text",
            html_body="<p>HTML text</p>",
        )

        self.assertTrue(result)

        mock_get_connection.assert_called_once_with(
            fail_silently=False,
            timeout=25.0,
        )

        mock_email_class.assert_called_once_with(
            subject="Test newsletter",
            body="Plain text",
            from_email="NetVibe <noreply@example.com>",
            to=["subscriber@example.com"],
            connection=mock_get_connection.return_value,
        )

        mock_message.attach_alternative.assert_called_once_with(
            "<p>HTML text</p>",
            "text/html",
        )

        mock_message.send.assert_called_once_with(
            fail_silently=False
        )

    @override_settings(
        NEWSLETTER_EMAIL_TIMEOUT=15
    )
    @patch("newsletter.emails.EmailMultiAlternatives")
    @patch("newsletter.emails.get_connection")
    def test_connection_timeout_becomes_email_error(
        self,
        mock_get_connection,
        mock_email_class,
    ):
        mock_message = mock_email_class.return_value
        mock_message.send.side_effect = TimeoutError(
            "Simulated SMTP timeout"
        )

        with self.assertLogs(
            "newsletter.emails",
            level="WARNING",
        ):
            with self.assertRaises(
                NewsletterEmailError
            ):
                _send_newsletter_email(
                    subject="Test newsletter",
                    recipient="subscriber@example.com",
                    text_body="Plain text",
                    html_body="<p>HTML text</p>",
                )

        mock_get_connection.assert_called_once_with(
            fail_silently=False,
            timeout=15.0,
        )

    @override_settings(
        NEWSLETTER_EMAIL_TIMEOUT=20
    )
    @patch("newsletter.emails.EmailMultiAlternatives")
    @patch("newsletter.emails.get_connection")
    def test_unconfirmed_send_raises_email_error(
        self,
        mock_get_connection,
        mock_email_class,
    ):
        mock_email_class.return_value.send.return_value = 0

        with self.assertRaises(
            NewsletterEmailError
        ):
            _send_newsletter_email(
                subject="Test newsletter",
                recipient="subscriber@example.com",
                text_body="Plain text",
                html_body="<p>HTML text</p>",
            )
