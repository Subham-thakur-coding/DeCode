
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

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

    @patch("projects.github_views.get_repository_overview")
    def test_public_project_accessible_anonymously(self, mock_api):
        mock_api.return_value = {
            "details": {"full_name": "django/django"},
            "branches": [],
            "commits": [],
            "issues": [],
            "pull_requests": [],
            "warnings": [],
        }

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "django/django")

    @patch("projects.github_views.get_repository_overview")
    def test_private_project_hidden_from_anonymous_user(
        self, mock_api
    ):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_private_project_hidden_from_other_user(
        self, mock_api
    ):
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

        mock_api.return_value = {
            "details": {"full_name": "django/django"},
            "branches": [],
            "commits": [],
            "issues": [],
            "pull_requests": [],
            "warnings": [],
        }

        self.client.force_login(self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    @patch("projects.github_views.get_repository_overview")
    def test_draft_project_hidden_from_other_users(
        self, mock_api
    ):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])

        self.client.force_login(self.other_user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_cancelled_project_hidden_from_other_users(
        self, mock_api
    ):
        self.project.status = Project.Status.CANCELLED
        self.project.save(update_fields=["status"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()

    @patch("projects.github_views.get_repository_overview")
    def test_api_failure_does_not_crash_dashboard(self, mock_api):
        from .github_api import GitHubAPIError

        mock_api.side_effect = GitHubAPIError(
            "GitHub is temporarily unavailable."
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Repository unavailable",
        )

    @patch("projects.github_views.get_repository_overview")
    def test_missing_repository_returns_404(self, mock_api):
        self.project.repository_url = ""
        self.project.save(update_fields=["repository_url"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mock_api.assert_not_called()
