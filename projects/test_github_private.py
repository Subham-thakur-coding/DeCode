from unittest.mock import Mock, patch

import requests
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .github_api import (
    GitHubAPIError,
    GitHubNotFoundError,
    get_repository_details,
    github_get,
)
from .github_app import get_private_repository_token
from .github_views import _cache_key
from .models import Project


User = get_user_model()

PRIVATE_REPOSITORY_URL = (
    "https://github.com/Subham-thakur-coding/QRQ"
)

GITHUB_ACCOUNT_ID = 123456789


def private_overview():
    return {
        "details": {
            "name": "QRQ",
            "full_name": "Subham-thakur-coding/QRQ",
            "description": "Private repository test",
            "html_url": PRIVATE_REPOSITORY_URL,
            "language": "Python",
            "stars": 0,
            "forks": 0,
            "open_issues": 0,
            "default_branch": "main",
            "updated_at": None,
            "visibility": "private",
        },
        "branches": [
            {
                "name": "main",
                "protected": False,
            }
        ],
        "commits": [],
        "issues": [],
        "pull_requests": [],
        "warnings": [],
    }


class GitHubPrivateAPITests(SimpleTestCase):

    @patch("projects.github_api.github_get")
    def test_private_repository_requires_token(
        self,
        mock_get,
    ):
        mock_get.return_value = {
            "name": "QRQ",
            "private": True,
        }

        with self.assertRaises(GitHubNotFoundError):
            get_repository_details(
                PRIVATE_REPOSITORY_URL
            )

    @patch("projects.github_api.github_get")
    def test_private_repository_requires_explicit_permission(
        self,
        mock_get,
    ):
        mock_get.return_value = {
            "name": "QRQ",
            "private": True,
        }

        with self.assertRaises(GitHubNotFoundError):
            get_repository_details(
                PRIVATE_REPOSITORY_URL,
                token="test-token",
                allow_private=False,
            )

    @patch("projects.github_api.github_get")
    def test_private_repository_allowed_with_token(
        self,
        mock_get,
    ):
        mock_get.return_value = {
            "name": "QRQ",
            "full_name": "Subham-thakur-coding/QRQ",
            "private": True,
        }

        details = get_repository_details(
            PRIVATE_REPOSITORY_URL,
            token="test-token",
            allow_private=True,
        )

        self.assertEqual(
            details["visibility"],
            "private",
        )

        self.assertEqual(
            mock_get.call_args.kwargs["token"],
            "test-token",
        )

    @patch("projects.github_api.github_get")
    def test_missing_visibility_is_rejected(
        self,
        mock_get,
    ):
        mock_get.return_value = {
            "name": "QRQ",
        }

        with self.assertRaises(GitHubAPIError):
            get_repository_details(
                PRIVATE_REPOSITORY_URL,
                token="test-token",
                allow_private=True,
            )

    @patch("projects.github_api.requests.get")
    def test_authenticated_request_sends_token(
        self,
        mock_get,
    ):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.json.return_value = {
            "name": "QRQ",
        }

        mock_get.return_value = response

        github_get(
            "/repos/Subham-thakur-coding/QRQ",
            token="test-token",
        )

        headers = mock_get.call_args.kwargs["headers"]

        self.assertEqual(
            headers["Authorization"],
            "Bearer test-token",
        )

        self.assertFalse(
            mock_get.call_args.kwargs["allow_redirects"]
        )

    @patch("projects.github_api.requests.get")
    def test_public_request_does_not_send_token(
        self,
        mock_get,
    ):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.json.return_value = {
            "name": "django",
        }

        mock_get.return_value = response

        github_get("/repos/django/django")

        headers = mock_get.call_args.kwargs["headers"]

        self.assertNotIn(
            "Authorization",
            headers,
        )

    @patch("projects.github_api.requests.get")
    def test_private_request_network_failure(
        self,
        mock_get,
    ):
        mock_get.side_effect = requests.Timeout()

        with self.assertRaises(GitHubAPIError):
            github_get(
                "/repos/Subham-thakur-coding/QRQ",
                token="test-token",
            )


class GitHubAppAuthorizationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="private-owner@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="private-other@example.com",
            password="TestPassword123!",
        )

        SocialAccount.objects.create(
            user=cls.owner,
            provider="github",
            uid=str(GITHUB_ACCOUNT_ID),
        )

    @staticmethod
    def installation_data(
        account_id=GITHUB_ACCOUNT_ID,
        login="Subham-thakur-coding",
        account_type="User",
    ):
        return {
            "id": 182943817,
            "account": {
                "id": account_id,
                "login": login,
                "type": account_type,
            }
        }

    @patch(
        "projects.github_app._app_request"
    )
    @patch(
        "projects.github_app._create_app_jwt",
        return_value="test-app-jwt",
    )
    @patch(
        "projects.github_app._get_configuration",
        return_value=(
            "5800876",
            "182943817",
            "test-key-path",
        ),
    )
    def test_linked_owner_receives_token(
        self,
        mock_config,
        mock_jwt,
        mock_request,
    ):
        mock_request.side_effect = [
            self.installation_data(),
            {"token": "test-installation-token"},
        ]

        token = get_private_repository_token(
            self.owner,
            PRIVATE_REPOSITORY_URL,
        )

        self.assertEqual(
            token,
            "test-installation-token",
        )

        self.assertEqual(
            mock_request.call_count,
            2,
        )

        token_request = mock_request.call_args

        self.assertEqual(
            token_request.args[0],
            "POST",
        )

        self.assertEqual(
            token_request.kwargs["json"],
            {"repositories": ["QRQ"]},
        )

    @patch(
        "projects.github_app._app_request"
    )
    @patch(
        "projects.github_app._create_app_jwt",
        return_value="test-app-jwt",
    )
    @patch(
        "projects.github_app._get_configuration",
        return_value=(
            "5800876",
            "182943817",
            "test-key-path",
        ),
    )
    def test_unlinked_user_denied(
        self,
        mock_config,
        mock_jwt,
        mock_request,
    ):
        mock_request.return_value = (
            self.installation_data()
        )

        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(
                self.other_user,
                PRIVATE_REPOSITORY_URL,
            )

        # No installation token may be issued.
        self.assertEqual(
            mock_request.call_count,
            1,
        )

    @patch(
        "projects.github_app._app_request"
    )
    @patch(
        "projects.github_app._create_app_jwt",
        return_value="test-app-jwt",
    )
    @patch(
        "projects.github_app._get_configuration",
        return_value=(
            "5800876",
            "182943817",
            "test-key-path",
        ),
    )
    def test_wrong_repository_owner_denied(
        self,
        mock_config,
        mock_jwt,
        mock_request,
    ):
        mock_request.return_value = (
            self.installation_data()
        )

        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(
                self.owner,
                "https://github.com/another-user/QRQ",
            )

        self.assertEqual(
            mock_request.call_count,
            1,
        )

    @patch(
        "projects.github_app._app_request"
    )
    @patch(
        "projects.github_app._create_app_jwt",
        return_value="test-app-jwt",
    )
    @patch(
        "projects.github_app._get_configuration",
        return_value=(
            "5800876",
            "182943817",
            "test-key-path",
        ),
    )
    def test_mismatched_github_account_denied(
        self,
        mock_config,
        mock_jwt,
        mock_request,
    ):
        mock_request.return_value = (
            self.installation_data(
                account_id=987654321,
            )
        )

        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(
                self.owner,
                PRIVATE_REPOSITORY_URL,
            )

        self.assertEqual(
            mock_request.call_count,
            1,
        )

    @patch(
        "projects.github_app._app_request"
    )
    @patch(
        "projects.github_app._create_app_jwt",
        return_value="test-app-jwt",
    )
    @patch(
        "projects.github_app._get_configuration",
        return_value=(
            "5800876",
            "182943817",
            "test-key-path",
        ),
    )
    def test_organization_installation_denied(
        self,
        mock_config,
        mock_jwt,
        mock_request,
    ):
        mock_request.return_value = (
            self.installation_data(
                account_type="Organization",
            )
        )

        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(
                self.owner,
                PRIVATE_REPOSITORY_URL,
            )

        self.assertEqual(
            mock_request.call_count,
            1,
        )


class GitHubPrivateDashboardTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="dashboard-owner@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="dashboard-other@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Private GitHub Dashboard Test",
            slug="private-github-dashboard-test",
            summary="Private repository access tests.",
            description="Testing GitHub dashboard security.",
            repository_url=PRIVATE_REPOSITORY_URL,
            is_public=True,
            status=Project.Status.RECRUITING,
        )

        cls.url = reverse(
            "projects:github_dashboard",
            kwargs={"slug": cls.project.slug},
        )

    def setUp(self):
        cache.clear()

    @patch(
        "projects.github_views.get_private_repository_token"
    )
    @patch(
        "projects.github_views.get_repository_overview"
    )
    def test_owner_can_view_private_repository(
        self,
        mock_overview,
        mock_token,
    ):
        mock_token.return_value = "test-token"

        def fetch_overview(
            repository_url,
            token=None,
            allow_private=False,
        ):
            if token is None:
                raise GitHubNotFoundError(
                    "Not publicly accessible."
                )

            return private_overview()

        mock_overview.side_effect = fetch_overview

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Subham-thakur-coding/QRQ",
        )

        mock_token.assert_called_once()

    @patch(
        "projects.github_views.get_private_repository_token"
    )
    @patch(
        "projects.github_views.get_repository_overview"
    )
    def test_anonymous_cannot_fetch_private_data(
        self,
        mock_overview,
        mock_token,
    ):
        mock_overview.side_effect = GitHubNotFoundError(
            "Not publicly accessible."
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Private repository test",
        )

        mock_token.assert_not_called()

    @patch(
        "projects.github_views.get_private_repository_token"
    )
    @patch(
        "projects.github_views.get_repository_overview"
    )
    def test_other_user_cannot_fetch_private_data(
        self,
        mock_overview,
        mock_token,
    ):
        mock_overview.side_effect = GitHubNotFoundError(
            "Not publicly accessible."
        )

        self.client.force_login(self.other_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Private repository test",
        )

        mock_token.assert_not_called()

    @patch(
        "projects.github_views.get_private_repository_token"
    )
    @patch(
        "projects.github_views.get_repository_overview"
    )
    def test_private_cache_requires_reauthorization(
        self,
        mock_overview,
        mock_token,
    ):
        private_key = _cache_key(
            self.project,
            "private",
            user_id=self.owner.pk,
        )

        cache.set(
            private_key,
            private_overview(),
            timeout=60,
        )

        mock_overview.side_effect = GitHubNotFoundError(
            "Not publicly accessible."
        )

        mock_token.side_effect = GitHubNotFoundError(
            "Account no longer authorized."
        )

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Private repository test",
        )

        mock_token.assert_called_once()

    def test_public_private_cache_keys_are_different(self):
        public_key = _cache_key(
            self.project,
            "public",
        )

        private_key = _cache_key(
            self.project,
            "private",
            user_id=self.owner.pk,
        )

        other_private_key = _cache_key(
            self.project,
            "private",
            user_id=self.other_user.pk,
        )

        self.assertNotEqual(
            public_key,
            private_key,
        )

        self.assertNotEqual(
            private_key,
            other_private_key,
        )

    @patch(
        "projects.github_views.get_private_repository_token"
    )
    @patch(
        "projects.github_views.get_repository_overview"
    )
    def test_private_project_hidden_from_other_user(
        self,
        mock_overview,
        mock_token,
    ):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.client.force_login(self.other_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

        mock_overview.assert_not_called()
        mock_token.assert_not_called()


class GitHubPrivateOverviewValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="validation-owner@example.com",
            password="TestPassword123!",
        )
        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Repository Validation Test",
            slug="repository-validation-test",
            summary="Repository validation tests.",
            description="Repository validation tests.",
            repository_url=PRIVATE_REPOSITORY_URL,
            is_public=True,
            status=Project.Status.RECRUITING,
        )
        cls.url = reverse(
            "projects:github_dashboard",
            kwargs={"slug": cls.project.slug},
        )

    def setUp(self):
        cache.clear()
        self.client.force_login(self.owner)

    def _fetch(self, overview):
        def fetch(repository_url, token=None, allow_private=False):
            if token is None:
                raise GitHubNotFoundError("Not publicly accessible.")
            return overview
        return fetch

    @patch("projects.github_views.get_private_repository_token", return_value="test-token")
    @patch("projects.github_views.get_repository_overview")
    def test_private_overview_with_wrong_repository_is_rejected(self, mock_overview, mock_token):
        overview = private_overview()
        overview["details"]["full_name"] = "another-user/QRQ"
        mock_overview.side_effect = self._fetch(overview)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["overview"])
        self.assertIsNotNone(response.context["github_error"])
        self.assertIsNone(cache.get(_cache_key(self.project, "private", self.owner.pk)))

    @patch("projects.github_views.get_private_repository_token", return_value="test-token")
    @patch("projects.github_views.get_repository_overview")
    def test_private_overview_without_verified_visibility_is_rejected(self, mock_overview, mock_token):
        overview = private_overview()
        del overview["details"]["visibility"]
        mock_overview.side_effect = self._fetch(overview)
        response = self.client.get(self.url)
        self.assertIsNone(response.context["overview"])
        self.assertIsNone(cache.get(_cache_key(self.project, "private", self.owner.pk)))

    @patch("projects.github_views.get_private_repository_token", return_value="test-token")
    @patch("projects.github_views.get_repository_overview")
    def test_private_overview_malformed_sections_are_rejected(self, mock_overview, mock_token):
        overview = private_overview()
        overview["commits"] = "not-a-list"
        mock_overview.side_effect = self._fetch(overview)
        response = self.client.get(self.url)
        self.assertIsNone(response.context["overview"])
        self.assertIsNone(cache.get(_cache_key(self.project, "private", self.owner.pk)))

    @patch("projects.github_views.get_private_repository_token", return_value="test-token")
    @patch("projects.github_views.get_repository_overview")
    def test_poisoned_private_cache_is_rejected(self, mock_overview, mock_token):
        key = _cache_key(self.project, "private", self.owner.pk)
        overview = private_overview()
        overview["details"]["full_name"] = "someone-else/QRQ"
        cache.set(key, overview, timeout=60)
        mock_overview.side_effect = self._fetch(private_overview())
        response = self.client.get(self.url)
        self.assertEqual(response.context["overview"]["details"]["full_name"], "Subham-thakur-coding/QRQ")
        self.assertEqual(cache.get(key)["details"]["full_name"], "Subham-thakur-coding/QRQ")

    @patch("projects.github_views.get_private_repository_token", return_value="test-token")
    @patch("projects.github_views.get_repository_overview")
    def test_valid_private_overview_is_cached(self, mock_overview, mock_token):
        mock_overview.side_effect = self._fetch(private_overview())
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cache.get(_cache_key(self.project, "private", self.owner.pk))["details"]["visibility"], "private")


class GitHubMultiUserInstallationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.first = User.objects.create_user(
            email="multi-first@example.com", password="TestPassword123!"
        )
        cls.second = User.objects.create_user(
            email="multi-second@example.com", password="TestPassword123!"
        )
        SocialAccount.objects.create(
            user=cls.first, provider="github", uid="111"
        )
        SocialAccount.objects.create(
            user=cls.second, provider="github", uid="222"
        )

    @staticmethod
    def installation(installation_id, account_id, login):
        return {
            "id": installation_id,
            "account": {"id": account_id, "login": login, "type": "User"},
        }

    @patch("projects.github_app._app_request")
    @patch("projects.github_app._create_app_jwt", return_value="app-jwt")
    @patch("projects.github_app._get_configuration", return_value=("5800876", "", "key.pem"))
    def test_two_developers_use_different_installations(self, config, jwt_mock, request):
        request.side_effect = [
            self.installation(101, 111, "firstdev"), {"token": "first-token"},
            self.installation(202, 222, "seconddev"), {"token": "second-token"},
        ]
        self.assertEqual(
            get_private_repository_token(self.first, "https://github.com/firstdev/app"),
            "first-token",
        )
        self.assertEqual(
            get_private_repository_token(self.second, "https://github.com/seconddev/api"),
            "second-token",
        )
        self.assertEqual(request.call_args_list[0].args[1], "/repos/firstdev/app/installation")
        self.assertEqual(request.call_args_list[1].args[1], "/app/installations/101/access_tokens")
        self.assertEqual(request.call_args_list[1].kwargs["json"], {"repositories": ["app"]})
        self.assertEqual(request.call_args_list[2].args[1], "/repos/seconddev/api/installation")
        self.assertEqual(request.call_args_list[3].args[1], "/app/installations/202/access_tokens")
        self.assertEqual(request.call_args_list[3].kwargs["json"], {"repositories": ["api"]})

    @patch("projects.github_app._app_request")
    @patch("projects.github_app._create_app_jwt", return_value="app-jwt")
    @patch("projects.github_app._get_configuration", return_value=("5800876", "", "key.pem"))
    def test_other_developer_cannot_use_first_installation(self, config, jwt_mock, request):
        request.return_value = self.installation(101, 111, "firstdev")
        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(self.second, "https://github.com/firstdev/app")
        request.assert_called_once()

    @patch("projects.github_app._app_request")
    @patch("projects.github_app._create_app_jwt", return_value="app-jwt")
    @patch("projects.github_app._get_configuration", return_value=("5800876", "", "key.pem"))
    def test_missing_installation_id_is_rejected(self, config, jwt_mock, request):
        request.return_value = {
            "account": {"id": 111, "login": "firstdev", "type": "User"}
        }
        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(self.first, "https://github.com/firstdev/app")
        request.assert_called_once()

    @patch("projects.github_app._app_request", side_effect=GitHubNotFoundError("Missing installation"))
    @patch("projects.github_app._create_app_jwt", return_value="app-jwt")
    @patch("projects.github_app._get_configuration", return_value=("5800876", "", "key.pem"))
    def test_repository_without_installation_is_denied(self, config, jwt_mock, request):
        with self.assertRaises(GitHubNotFoundError):
            get_private_repository_token(self.first, "https://github.com/firstdev/app")
        request.assert_called_once()

    @patch("projects.github_app.requests.request")
    def test_github_app_404_is_not_found(self, request):
        response = Mock()
        response.status_code = 404
        response.ok = False
        request.return_value = response
        from .github_app import _app_request
        with self.assertRaises(GitHubNotFoundError):
            _app_request("GET", "/repos/firstdev/app/installation", "jwt")
