from unittest.mock import patch

from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from accounts.social_adapter import DeCodeSocialAccountAdapter


class GitHubVerificationV101Tests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get("/")
        self.request.session = self.client.session
        self.adapter = DeCodeSocialAccountAdapter(self.request)

    def make_sociallogin(self, email, verified, provider="github"):
        user = get_user_model()(
            email=email,
            first_name="GitHub",
            last_name="Developer",
        )
        return SocialLogin(
            user=user,
            account=SocialAccount(
                provider=provider,
                uid=f"test-{provider}-{verified}",
            ),
            email_addresses=[
                EmailAddress(email=email, verified=verified),
            ],
        )

    def save_with_mocked_allauth(self, sociallogin):
        def save_user(request, login, form=None):
            login.user.save()
            return login.user

        with patch.object(
            DefaultSocialAccountAdapter,
            "save_user",
            autospec=True,
            side_effect=lambda adapter, request, login, form=None:
                save_user(request, login, form),
        ):
            return self.adapter.save_user(
                self.request,
                sociallogin,
            )

    def test_verified_github_email_sets_custom_flag(self):
        sociallogin = self.make_sociallogin(
            "verified@example.com", True
        )
        user = self.save_with_mocked_allauth(sociallogin)

        user.refresh_from_db()
        self.assertTrue(user.is_email_verified)

    def test_unverified_github_email_does_not_set_flag(self):
        sociallogin = self.make_sociallogin(
            "unverified@example.com", False
        )
        user = self.save_with_mocked_allauth(sociallogin)

        user.refresh_from_db()
        self.assertFalse(user.is_email_verified)

    def test_other_provider_does_not_set_flag(self):
        sociallogin = self.make_sociallogin(
            "other@example.com", True, provider="google"
        )
        user = self.save_with_mocked_allauth(sociallogin)

        user.refresh_from_db()
        self.assertFalse(user.is_email_verified)

    def test_mismatched_verified_email_does_not_set_flag(self):
        sociallogin = self.make_sociallogin(
            "primary@example.com", False
        )
        sociallogin.email_addresses.append(
            EmailAddress(
                email="different@example.com",
                verified=True,
            )
        )
        user = self.save_with_mocked_allauth(sociallogin)

        user.refresh_from_db()
        self.assertFalse(user.is_email_verified)
