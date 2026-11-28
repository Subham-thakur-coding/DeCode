from django.contrib.auth import get_user_model
from accounts.verification_tokens import email_verification_token_generator
from django.test import TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


class EmailVerificationSecurityTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            email="verify-sec004@example.com",
            password="SecureTestPassword123!",
            is_email_verified=False,
        )
        self.uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )
        self.token = email_verification_token_generator.make_token(self.user)
        self.url = reverse(
            "accounts:verify_email",
            kwargs={"uidb64": self.uid, "token": self.token},
        )

    def test_get_displays_confirmation_without_verifying(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Verify my email")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_post_verifies_and_redirects(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("accounts:login"),
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)

    def test_invalid_token_rejected_for_get_and_post(self):
        invalid_url = reverse(
            "accounts:verify_email",
            kwargs={
                "uidb64": self.uid,
                "token": "invalid-token",
            },
        )
        self.assertEqual(
            self.client.get(invalid_url).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(invalid_url).status_code,
            400,
        )
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_csrf_protection_on_post(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        response = client.post(self.url)
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_repeated_post_is_idempotent(self):
        self.client.post(self.url)
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("accounts:login"),
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)
