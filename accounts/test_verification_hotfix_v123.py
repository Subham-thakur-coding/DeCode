from unittest.mock import patch

from django.contrib.auth import get_user_model
from accounts.verification_tokens import email_verification_token_generator
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


@override_settings(
    CACHES={
        "default": {
            "BACKEND": (
                "django.core.cache.backends.locmem.LocMemCache"
            ),
            "LOCATION": "verification-hotfix-v123-tests",
        }
    },
    ALLOWED_HOSTS=["testserver"],
    CSRF_TRUSTED_ORIGINS=[],
)
class VerificationHotfixTests(TestCase):

    def setUp(self):
        cache.clear()

        self.user = get_user_model().objects.create_user(
            email="hotfix-test@example.com",
            password="SecureTestPassword123!",
            is_email_verified=False,
        )

        self.uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )

        self.token = email_verification_token_generator.make_token(
            self.user
        )

        self.verify_url = reverse(
            "accounts:verify_email",
            kwargs={
                "uidb64": self.uid,
                "token": self.token,
            },
        )

        self.resend_url = reverse(
            "accounts:resend_verification"
        )

    def tearDown(self):
        cache.clear()

    def test_confirmation_security_headers(self):
        response = self.client.get(self.verify_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Referrer-Policy"],
            "same-origin",
        )
        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_https_same_origin_verification(self):
        client = Client(enforce_csrf_checks=True)

        client.get(self.verify_url, secure=True)

        response = client.post(
            self.verify_url,
            {
                "csrfmiddlewaretoken":
                    client.cookies["csrftoken"].value,
            },
            secure=True,
            HTTP_ORIGIN="https://testserver",
        )

        self.assertEqual(response.status_code, 302)

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)

    def test_null_origin_still_rejected(self):
        client = Client(enforce_csrf_checks=True)

        client.get(self.verify_url, secure=True)

        response = client.post(
            self.verify_url,
            {
                "csrfmiddlewaretoken":
                    client.cookies["csrftoken"].value,
            },
            secure=True,
            HTTP_ORIGIN="null",
        )

        self.assertEqual(response.status_code, 403)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_invalid_link_offers_recovery(self):
        url = reverse(
            "accounts:verify_email",
            kwargs={
                "uidb64": self.uid,
                "token": "invalid-token",
            },
        )

        response = self.client.get(url)

        self.assertContains(
            response,
            self.resend_url,
            status_code=400,
        )

    def test_expired_link_offers_recovery(self):
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            response = self.client.get(self.verify_url)

        self.assertContains(
            response,
            self.resend_url,
            status_code=400,
        )

    def test_login_offers_resend(self):
        response = self.client.get(
            reverse("accounts:login")
        )

        self.assertContains(response, self.resend_url)

    def test_resend_get_does_not_send_email(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.get(self.resend_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Referrer-Policy"],
            "same-origin",
        )
        sender.assert_not_called()

    def test_resend_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            self.resend_url,
            {"email": self.user.email},
        )

        self.assertEqual(response.status_code, 403)

    def test_resend_with_valid_csrf(self):
        client = Client(enforce_csrf_checks=True)

        client.get(self.resend_url, secure=True)

        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = client.post(
                self.resend_url,
                {
                    "email": self.user.email,
                    "csrfmiddlewaretoken":
                        client.cookies["csrftoken"].value,
                },
                secure=True,
                HTTP_ORIGIN="https://testserver",
            )

        self.assertEqual(response.status_code, 200)
        sender.assert_called_once()

    def test_unverified_account_receives_email(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email.upper()},
            )

        self.assertEqual(response.status_code, 200)
        sender.assert_called_once()

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_unknown_email_receives_generic_response(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": "unknown@example.com"},
            )

        self.assertContains(
            response,
            "If an eligible unverified account exists",
        )
        sender.assert_not_called()

    def test_verified_account_does_not_receive_email(self):
        self.user.is_email_verified = True
        self.user.save(update_fields=["is_email_verified"])

        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(response.status_code, 200)
        sender.assert_not_called()

    def test_inactive_account_does_not_receive_email(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(response.status_code, 200)
        sender.assert_not_called()

    def test_staff_account_does_not_receive_email(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])

        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(response.status_code, 200)
        sender.assert_not_called()

    def test_ip_cooldown(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            first = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

            second = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        sender.assert_called_once()

    def test_email_cooldown_across_ips(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            for ip in ["192.0.2.1", "192.0.2.2"]:
                response = self.client.post(
                    self.resend_url,
                    {"email": self.user.email},
                    REMOTE_ADDR=ip,
                )

                self.assertEqual(
                    response.status_code, 200
                )

        sender.assert_called_once()

    def test_cache_failure_blocks_email(self):
        with patch(
            "accounts.views.cache.add",
            side_effect=RuntimeError("Cache unavailable"),
        ), patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(response.status_code, 503)
        sender.assert_not_called()

    def test_delivery_failure_does_not_disclose_account(self):
        with patch(
            "accounts.views.send_verification_email",
            side_effect=RuntimeError("Delivery unavailable"),
        ):
            response = self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertContains(
            response,
            "If an eligible unverified account exists",
        )

    def test_invalid_email_rejected(self):
        with patch(
            "accounts.views.send_verification_email"
        ) as sender:
            response = self.client.post(
                self.resend_url,
                {"email": "invalid-email"},
            )

        self.assertEqual(response.status_code, 400)
        sender.assert_not_called()

    def test_resend_does_not_create_duplicate_account(self):
        before = get_user_model().objects.count()

        with patch(
            "accounts.views.send_verification_email"
        ):
            self.client.post(
                self.resend_url,
                {"email": self.user.email},
            )

        self.assertEqual(
            get_user_model().objects.count(),
            before,
        )
