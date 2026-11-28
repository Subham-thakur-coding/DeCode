from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase
from django.urls import reverse, resolve
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts.verification_tokens import (
    email_verification_token_generator,
)


class TokenPurposeIsolationTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="token-isolation@example.com",
            password="Temporary-QA-Password-4827!",
            first_name="Token",
            last_name="Isolation",
        )

        self.uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )

        self.generator = email_verification_token_generator

    def verification_url(self, token):
        return reverse(
            "accounts:verify_email",
            kwargs={
                "uidb64": self.uid,
                "token": token,
            },
        )

    def test_valid_verification_token(self):
        token = self.generator.make_token(self.user)

        self.assertTrue(
            self.generator.check_token(self.user, token)
        )

    def test_verification_token_rejected_by_reset_generator(self):
        token = self.generator.make_token(self.user)

        self.assertFalse(
            default_token_generator.check_token(
                self.user, token
            )
        )

    def test_reset_token_rejected_by_verification_generator(self):
        token = default_token_generator.make_token(self.user)

        self.assertFalse(
            self.generator.check_token(self.user, token)
        )

    def test_actual_reset_route_rejects_verification_token(self):
        token = self.generator.make_token(self.user)

        url = reverse(
            "accounts:password_reset_confirm",
            kwargs={
                "uidb64": self.uid,
                "token": token,
            },
        )

        match = resolve(url)

        generator = match.func.view_initkwargs.get(
            "token_generator",
            match.func.view_class.token_generator,
        )

        self.assertFalse(
            generator.check_token(self.user, token)
        )

        response = self.client.get(url, secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["validlink"])

    def test_legacy_token_offers_verification_recovery(self):
        token = default_token_generator.make_token(self.user)

        response = self.client.get(
            self.verification_url(token),
            secure=True,
        )

        self.assertEqual(response.status_code, 400)

        self.assertContains(
            response,
            reverse("accounts:resend_verification"),
            status_code=400,
        )

        self.user.refresh_from_db()

        self.assertFalse(self.user.is_email_verified)

    def test_legacy_token_cannot_verify_using_post(self):
        token = default_token_generator.make_token(self.user)

        response = self.client.post(
            self.verification_url(token),
            secure=True,
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()

        self.assertFalse(self.user.is_email_verified)

    def test_valid_token_verifies_and_is_invalidated(self):
        token = self.generator.make_token(self.user)

        response = self.client.post(
            self.verification_url(token),
            secure=True,
        )

        self.assertEqual(response.status_code, 302)

        self.user.refresh_from_db()

        self.assertTrue(self.user.is_email_verified)

        self.assertFalse(
            self.generator.check_token(self.user, token)
        )

    def test_expired_verification_token_rejected(self):
        earlier = self.generator._now() - timedelta(
            seconds=3601
        )

        with patch.object(
            self.generator,
            "_now",
            return_value=earlier,
        ):
            token = self.generator.make_token(self.user)

        self.assertFalse(
            self.generator.check_token(self.user, token)
        )

    def test_password_change_invalidates_verification_token(self):
        token = self.generator.make_token(self.user)

        self.user.set_password(
            "Different-QA-Password-7391!"
        )

        self.user.save(update_fields=["password"])

        self.assertFalse(
            self.generator.check_token(self.user, token)
        )

    def test_email_change_invalidates_verification_token(self):
        token = self.generator.make_token(self.user)

        self.user.email = "changed@example.com"
        self.user.save(update_fields=["email"])

        self.assertFalse(
            self.generator.check_token(self.user, token)
        )

    def test_existing_password_reset_generator_preserved(self):
        token = default_token_generator.make_token(self.user)

        self.assertTrue(
            default_token_generator.check_token(
                self.user, token
            )
        )

    def test_token_cannot_verify_different_user(self):
        token = self.generator.make_token(self.user)

        other = get_user_model().objects.create_user(
            email="other-token@example.com",
            password="Temporary-QA-Password-4827!",
        )

        self.assertFalse(
            self.generator.check_token(other, token)
        )
