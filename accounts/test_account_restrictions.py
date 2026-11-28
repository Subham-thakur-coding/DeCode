from accounts.verification_tokens import email_verification_token_generator

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from moderation.models import AccountRestriction


User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@decode.test",
)
class AccountRestrictionSecurityTests(TestCase):

    PASSWORD = "SecureTestPassword#2026"
    NEW_PASSWORD = "UpdatedSecurePassword#2026"

    @classmethod
    def setUpTestData(cls):
        cls.moderator = User.objects.create_superuser(
            email="moderator-accounts@example.com",
            password=cls.PASSWORD,
            is_email_verified=True,
        )

        cls.user = User.objects.create_user(
            email="restricted-accounts@example.com",
            password=cls.PASSWORD,
            first_name="Restricted",
            last_name="Developer",
            is_email_verified=True,
        )

    def setUp(self):
        self.client.logout()

    def create_restriction(
        self,
        restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        expires_at=None,
        revoked_at=None,
    ):
        return AccountRestriction.objects.create(
            user=self.user,
            restriction_type=restriction_type,
            reason="Automated security test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=revoked_at,
            revoked_by=self.moderator if revoked_at else None,
        )

    def login_user(self, password=None):
        return self.client.post(
            reverse("accounts:login"),
            {
                "email": self.user.email,
                "password": password or self.PASSWORD,
            },
        )

    def request_password_reset(self):
        return self.client.post(
            reverse("accounts:password_reset"),
            {"email": self.user.email},
        )

    def get_reset_link(self):
        self.assertEqual(len(mail.outbox), 1)

        email_body = mail.outbox[0].body

        for line in email_body.splitlines():
            if "/reset/" in line and "/token/" not in line:
                return line.strip()

        self.fail("Password reset link was not found in the email.")

    def test_active_platform_restriction_does_not_block_login(self):
        self.create_restriction()

        response = self.login_user()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse("core:home"),
        )
        self.assertEqual(
            str(self.client.session.get("_auth_user_id")),
            str(self.user.pk),
        )

    def test_active_community_restriction_does_not_block_login(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.COMMUNITY
        )

        response = self.login_user()

        self.assertEqual(response.status_code, 302)

    def test_active_chat_restriction_does_not_block_login(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )

        response = self.login_user()

        self.assertEqual(response.status_code, 302)

    def test_active_projects_restriction_does_not_block_login(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PROJECTS
        )

        response = self.login_user()

        self.assertEqual(response.status_code, 302)

    def test_expired_platform_restriction_does_not_block_login(self):
        self.create_restriction(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        response = self.login_user()

        self.assertEqual(response.status_code, 302)

    def test_revoked_platform_restriction_does_not_block_login(self):
        self.create_restriction(
            revoked_at=timezone.now()
        )

        response = self.login_user()

        self.assertEqual(response.status_code, 302)

    def test_platform_restriction_does_not_bypass_invalid_password(self):
        self.create_restriction()

        response = self.client.post(
            reverse("accounts:login"),
            {
                "email": self.user.email,
                "password": "IncorrectPassword",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_inactive_user_cannot_login_even_with_restriction(self):
        self.create_restriction()

        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.login_user()

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_unverified_user_cannot_login_even_with_restriction(self):
        self.create_restriction()

        self.user.is_email_verified = False
        self.user.save(update_fields=["is_email_verified"])

        response = self.login_user()

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_restricted_user_can_logout(self):
        self.create_restriction()
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("accounts:logout")
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
        )
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_logout_requires_post(self):
        self.create_restriction()
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("accounts:logout")
        )

        self.assertEqual(response.status_code, 405)
        self.assertIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_restricted_user_can_request_password_reset(self):
        self.create_restriction()

        response = self.request_password_reset()

        self.assertRedirects(
            response,
            reverse("accounts:password_reset_done"),
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_restricted_user_can_complete_password_reset(self):
        self.create_restriction()

        response = self.request_password_reset()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

        uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )
        token = default_token_generator.make_token(self.user)

        reset_url = reverse(
            "accounts:password_reset_confirm",
            kwargs={
                "uidb64": uid,
                "token": token,
            },
        )

        response = self.client.get(reset_url)

        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            response.url,
            {
                "new_password1": self.NEW_PASSWORD,
                "new_password2": self.NEW_PASSWORD,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:password_reset_complete"),
        )

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password(self.NEW_PASSWORD)
        )

        self.assertTrue(
            AccountRestriction.objects.filter(
                user=self.user,
                restriction_type=(
                    AccountRestriction.RestrictionType.PLATFORM
                ),
                revoked_at__isnull=True,
            ).exists()
        )

    def test_restricted_user_cannot_reset_with_invalid_token(self):
        self.create_restriction()

        uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )

        response = self.client.get(
            reverse(
                "accounts:password_reset_confirm",
                kwargs={
                    "uidb64": uid,
                    "token": "invalid-token",
                },
            )
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()
        self.assertTrue(
            self.user.check_password(self.PASSWORD)
        )

    def test_restricted_user_can_verify_email(self):
        self.create_restriction()

        self.user.is_email_verified = False
        self.user.save(update_fields=["is_email_verified"])

        uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )
        token = email_verification_token_generator.make_token(self.user)

        response = self.client.post(
            reverse(
                "accounts:verify_email",
                kwargs={
                    "uidb64": uid,
                    "token": token,
                },
            )
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
        )

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)

    def test_restricted_user_cannot_verify_with_invalid_token(self):
        self.create_restriction()

        self.user.is_email_verified = False
        self.user.save(update_fields=["is_email_verified"])

        uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )

        response = self.client.get(
            reverse(
                "accounts:verify_email",
                kwargs={
                    "uidb64": uid,
                    "token": "invalid-token",
                },
            )
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_restricted_user_can_access_login_page(self):
        self.create_restriction()

        response = self.client.get(
            reverse("accounts:login")
        )

        self.assertEqual(response.status_code, 200)

    def test_restricted_user_can_access_password_reset_page(self):
        self.create_restriction()

        response = self.client.get(
            reverse("accounts:password_reset")
        )

        self.assertEqual(response.status_code, 200)

    def test_platform_restriction_remains_after_logout(self):
        restriction = self.create_restriction()
        self.client.force_login(self.user)

        self.client.post(reverse("accounts:logout"))

        restriction.refresh_from_db()

        self.assertIsNone(restriction.revoked_at)
        self.assertTrue(restriction.is_currently_active)

    def test_platform_restriction_remains_after_login(self):
        restriction = self.create_restriction()

        self.login_user()

        restriction.refresh_from_db()

        self.assertIsNone(restriction.revoked_at)
        self.assertTrue(restriction.is_currently_active)

    def test_platform_restriction_remains_after_email_verification(self):
        restriction = self.create_restriction()

        self.user.is_email_verified = False
        self.user.save(update_fields=["is_email_verified"])

        uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )
        token = email_verification_token_generator.make_token(self.user)

        self.client.post(
            reverse(
                "accounts:verify_email",
                kwargs={
                    "uidb64": uid,
                    "token": token,
                },
            )
        )

        restriction.refresh_from_db()

        self.assertIsNone(restriction.revoked_at)
        self.assertTrue(restriction.is_currently_active)
