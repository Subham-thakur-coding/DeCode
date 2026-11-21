from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(
    MAILERS={
        "default": {
            "BACKEND": "django.core.mail.backends.locmem.EmailBackend"
        }
    }
)
class RegistrationRedirectTests(TestCase):
    def test_valid_registration_redirects_to_login(self):
        email = "redirect-test@example.com"

        response = self.client.post(
            reverse("accounts:register"),
            {
                "first_name": "DeCode",
                "last_name": "Tester",
                "email": email,
                "password1": "StrongTestPassword123!",
                "password2": "StrongTestPassword123!",
                "terms": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )

        user = get_user_model().objects.get(email=email)

        self.assertFalse(user.is_email_verified)
        self.assertEqual(len(mail.outbox), 1)

        self.assertIn(
            "Verify your DeCode email address",
            mail.outbox[0].subject,
        )

        self.assertEqual(len(mail.outbox[0].alternatives), 1)