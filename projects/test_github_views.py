from unittest.mock import call, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .github_api import GitHubAPIError, GitHubNotFoundError
from .github_views import _cache_key
from .models import Project


User = get_user_model()


class GitHubDashboardPermissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="github-owner@example.com",
            password="TestPassword123!",
        )
        cls.other_user = User.objects.create_user(
            email="github-other@example.com",
            password="TestPassword123!",
        )
        cls.project = Project.objects.create(
            owner=cls.owner,
            title="GitHub Security Test",
            slug="github-security-test",
            summary="Testing repository dashboard permissions.",
            description="A project for testing GitHub access.",
            repository_url="https://github.com/django/django",
            is_public=True,
            status=Project.Status.RECRUITING,
        )
        cls.url = reverse(
            "projects:github_dashboard",
            kwargs={"slug": cls.project.slug},
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @staticmethod
    def repository_overview(visibility=None):
        details = {"full_name": "django/django"}
        if visibility is not None:
            details["visibility"] = visibility
        return {
            "details": details,
            "branches": [],
            "commits": [],
            "issues": [],
            "pull_requests": [],
            "warnings": [],
        }

    @patch("projects.github_views.get_repository_overview")
    def test_public_project_accessible_anonymously(self, mock_api):
        mock_api.return_value = self.repository_overview()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "django/django")

    @patch("projects.github_views.get_repository_overview")
    def test_private_project_hidden_from_anonymous_user(self, mock_api):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_private_project_hidden_from_other_user(self, mock_api):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])
        self.client.force_login(self.other_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_owner_can_access_private_project(self, mock_api):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])
        mock_api.return_value = self.repository_overview()
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    @patch("projects.github_views.get_repository_overview")
    def test_draft_project_hidden_from_other_users(self, mock_api):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])
        self.client.force_login(self.other_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_cancelled_project_hidden_from_other_users(self, mock_api):
        self.project.status = Project.Status.CANCELLED
        self.project.save(update_fields=["status"])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_api_failure_does_not_crash_dashboard(self, mock_api):
        mock_api.side_effect = GitHubAPIError(
            "GitHub is temporarily unavailable."
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repository unavailable")

    @patch("projects.github_views.get_repository_overview")
    def test_missing_repository_returns_404(self, mock_api):
        self.project.repository_url = ""
        self.project.save(update_fields=["repository_url"])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_public_repository_visibility_label(self, mock_api):
        mock_api.return_value = self.repository_overview("public")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Public repository")
        self.assertNotContains(response, "Private repository")
        mock_api.assert_called_once_with(self.project.repository_url)

    @patch("projects.github_views.get_repository_overview")
    @patch("projects.github_views.get_private_repository_token")
    def test_private_repository_visibility_label(self, mock_token, mock_api):
        self.client.force_login(self.owner)
        mock_token.return_value = "test-installation-token"
        mock_api.side_effect = [
            GitHubNotFoundError("Repository is not public."),
            self.repository_overview("private"),
        ]
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Private repository")
        self.assertNotContains(response, "Public repository")
        mock_token.assert_called_once_with(
            self.owner, self.project.repository_url
        )
        self.assertEqual(mock_api.call_count, 2)
        self.assertEqual(
            mock_api.call_args.kwargs,
            {"token": "test-installation-token", "allow_private": True},
        )

    @patch("projects.github_views.get_repository_overview")
    def test_unknown_visibility_is_not_labeled_public(self, mock_api):
        mock_api.return_value = self.repository_overview()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repository visibility unavailable")
        self.assertNotContains(response, "Public repository")
        self.assertNotContains(response, "Private repository")

    @patch("projects.github_views.get_repository_overview")
    def test_public_cache_reused_between_requests(self, mock_api):
        mock_api.return_value = self.repository_overview("public")
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        mock_api.assert_called_once_with(self.project.repository_url)

    @patch("projects.github_views.get_repository_overview")
    def test_public_cache_expiry_fetches_again(self, mock_api):
        mock_api.return_value = self.repository_overview("public")
        self.assertEqual(self.client.get(self.url).status_code, 200)
        cache.delete(_cache_key(self.project, "public"))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(mock_api.call_count, 2)

    @patch("projects.github_views.get_repository_overview")
    def test_corrupt_public_cache_is_replaced(self, mock_api):
        cache.set(_cache_key(self.project, "public"), {"details": "bad"})
        mock_api.return_value = self.repository_overview("public")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        mock_api.assert_called_once()
        self.assertEqual(
            cache.get(_cache_key(self.project, "public"))["details"]["visibility"],
            "public",
        )

    @patch("projects.github_views.get_repository_overview")
    def test_unknown_visibility_is_not_publicly_cached(self, mock_api):
        mock_api.return_value = self.repository_overview()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(mock_api.call_count, 2)
        self.assertIsNone(cache.get(_cache_key(self.project, "public")))

    @patch("projects.github_views.get_repository_overview")
    def test_repository_url_change_uses_new_public_cache_key(self, mock_api):
        mock_api.return_value = self.repository_overview("public")
        old_key = _cache_key(self.project, "public")
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.project.repository_url = "https://github.com/django/new-repo"
        self.project.save(update_fields=["repository_url"])
        new_key = _cache_key(self.project, "public")
        self.assertNotEqual(old_key, new_key)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(mock_api.call_count, 2)
        self.assertEqual(
            mock_api.call_args.args[0], self.project.repository_url
        )

    @patch("projects.github_views.get_repository_overview")
    @patch("projects.github_views.get_private_repository_token")
    def test_private_cache_hit_reauthorizes_owner(self, mock_token, mock_api):
        self.client.force_login(self.owner)
        mock_token.return_value = "test-installation-token"
        mock_api.side_effect = GitHubNotFoundError("Not public")
        cache.set(
            _cache_key(self.project, "private", user_id=self.owner.pk),
            self.repository_overview("private"),
        )
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(mock_token.call_count, 2)
        mock_api.assert_has_calls([
            call(self.project.repository_url),
            call(self.project.repository_url),
        ])
        self.assertEqual(mock_api.call_count, 2)

    @patch("projects.github_views.get_repository_overview")
    @patch("projects.github_views.get_private_repository_token")
    def test_private_cache_denied_after_authorization_revoked(self, mock_token, mock_api):
        self.client.force_login(self.owner)
        mock_api.side_effect = GitHubNotFoundError("Not public")
        mock_token.side_effect = GitHubAPIError("Access revoked")
        cache.set(
            _cache_key(self.project, "private", user_id=self.owner.pk),
            self.repository_overview("private"),
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repository unavailable")
        self.assertNotContains(response, "Private repository")
        mock_token.assert_called_once()
        mock_api.assert_called_once_with(self.project.repository_url)

    @patch("projects.github_views.get_repository_overview")
    @patch("projects.github_views.get_private_repository_token")
    def test_corrupt_private_cache_is_replaced(self, mock_token, mock_api):
        self.client.force_login(self.owner)
        mock_token.return_value = "test-installation-token"
        mock_api.side_effect = [
            GitHubNotFoundError("Not public"),
            self.repository_overview("private"),
        ]
        cache.set(
            _cache_key(self.project, "private", user_id=self.owner.pk),
            {"details": {"visibility": "private", "full_name": "wrong/repo"}},
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Private repository")
        self.assertEqual(mock_api.call_count, 2)
        mock_token.assert_called_once()
        self.assertEqual(
            cache.get(_cache_key(self.project, "private", user_id=self.owner.pk))
            ["details"]["full_name"],
            "django/django",
        )
