from unittest.mock import patch

from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.models import SocialAccount, SocialApp, SocialLogin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings


@override_settings(
    SOCIALACCOUNT_EMAIL_AUTHENTICATION=False,
    SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT=False,
)
class GitHubEmailCollisionTests(TestCase):
    def test_unlinked_github_email_cannot_authenticate_existing_user(self):
        User = get_user_model()

        existing_user = User.objects.create_user(
            email="existing@example.com",
            password="StrongTestPassword-123!",
            first_name="Existing",
            last_name="Developer",
            is_email_verified=True,
        )

        github_user = User(
            email="existing@example.com",
            first_name="GitHub",
            last_name="Developer",
        )

        social_login = SocialLogin(
            user=github_user,
            account=SocialAccount(
                provider="github",
                uid="github-email-collision-test",
            ),
        )

        request = RequestFactory().get("/accounts/github/login/callback/")
        request.session = self.client.session

        from allauth.socialaccount.providers import registry

        github_provider_class = registry.get_class("github")
        github_provider = github_provider_class(
            request=request,
            app=SocialApp(
                provider="github",
                name="GitHub Test Provider",
                client_id="test-client-id",
                secret="test-client-secret",
                settings={},
            ),
        )
        social_login.provider = github_provider

        adapter = get_adapter(request)

        with patch.object(
            adapter,
            "can_authenticate_by_email",
            wraps=adapter.can_authenticate_by_email,
        ) as authentication_check:
            allowed = adapter.can_authenticate_by_email(
                social_login,
                "existing@example.com",
            )

        self.assertFalse(allowed)
        authentication_check.assert_called_once()

        self.assertEqual(
            User.objects.filter(email="existing@example.com").count(),
            1,
        )

        self.assertFalse(
            SocialAccount.objects.filter(
                provider="github",
                uid="github-email-collision-test",
                user=existing_user,
            ).exists()
        )

    def test_github_lookup_does_not_claim_existing_password_account(self):
        User = get_user_model()

        existing_user = User.objects.create_user(
            email="collision@example.com",
            password="StrongTestPassword-123!",
            first_name="Existing",
            last_name="Developer",
            is_email_verified=True,
        )

        github_user = User(
            email="collision@example.com",
            first_name="GitHub",
            last_name="Developer",
        )

        request = RequestFactory().get("/accounts/github/login/callback/")
        request.session = self.client.session

        from allauth.socialaccount.providers import registry
        from allauth.core import context

        github_provider_class = registry.get_class("github")
        github_provider = github_provider_class(
            request=request,
            app=SocialApp(
                provider="github",
                name="GitHub Test Provider",
                client_id="test-client-id",
                secret="test-client-secret",
                settings={},
            ),
        )

        social_login = SocialLogin(
            user=github_user,
            account=SocialAccount(
                provider="github",
                uid="github-collision-lookup-test",
            ),
            provider=github_provider,
        )

        with context.request_context(request):
            social_login.lookup()

        self.assertFalse(social_login.is_existing)
        self.assertIsNone(social_login.user.pk)
        self.assertEqual(social_login.user.email, "collision@example.com")

        existing_user.refresh_from_db()
        self.assertTrue(
            existing_user.check_password("StrongTestPassword-123!")
        )

        self.assertEqual(
            User.objects.filter(email="collision@example.com").count(),
            1,
        )

        self.assertFalse(
            SocialAccount.objects.filter(
                provider="github",
                uid="github-collision-lookup-test",
            ).exists()
        )
