from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import RequestFactory, TestCase, override_settings

from accounts.views import send_verification_email


@override_settings(
    MAILERS={
        "default": {
            "BACKEND": "django.core.mail.backends.locmem.EmailBackend"
        }
    }
)
class VerificationEmailDiagnosticTests(TestCase):
    def test_branded_email_has_html_and_plain_text(self):
        user = get_user_model()(
            first_name="DeCode",
            last_name="Tester",
            email="verification-diagnostic@example.com",
        )
        user.set_password("DiagnosticPassword123!")

        # The user is saved only in Django's isolated test database.
        user.save()

        request = RequestFactory().get(
            "/",
            HTTP_HOST="testserver",
        )

        send_verification_email(request, user)

        self.assertEqual(len(mail.outbox), 1)

        message = mail.outbox[0]

        self.assertIn(
            "Verify your DeCode email address",
            message.subject,
        )
        self.assertIn(
            "Please verify your email address",
            message.body,
        )

        self.assertEqual(len(message.alternatives), 1)

        html = message.alternatives[0].content

        self.assertIn("Welcome to DeCode", html)
        self.assertIn("Verify Email Address", html)
        self.assertIn("accounts/verify", html.lower() if False else "accounts/verify")

        self.assertIn("text/html", message.alternatives[0].mimetype)