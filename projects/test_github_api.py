from unittest.mock import Mock, patch

import requests
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .github_api import (
    GitHubAPIError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    get_repository_branches,
    get_repository_commits,
    get_repository_details,
    get_repository_identity,
    get_repository_issues,
    get_repository_overview,
    get_repository_pull_requests,
    github_get,
)


REPOSITORY_URL = "https://github.com/django/django"


def mock_response(status=200, data=None, headers=None, text=""):
    response = Mock()
    response.status_code = status
    response.ok = 200 <= status < 300
    response.headers = headers or {}
    response.text = text
    response.json.return_value = data
    return response


class GitHubAPITests(SimpleTestCase):

    def test_repository_identity(self):
        self.assertEqual(
            get_repository_identity(REPOSITORY_URL),
            ("django", "django"),
        )

    def test_empty_repository_url(self):
        with self.assertRaises(ValidationError):
            get_repository_identity("")

    @patch("projects.github_api.requests.get")
    def test_successful_api_request(self, mock_get):
        mock_get.return_value = mock_response(
            data={"name": "django"}
        )

        result = github_get("/repos/django/django")

        self.assertEqual(result["name"], "django")
        args, kwargs = mock_get.call_args

        self.assertEqual(
            args[0],
            "https://api.github.com/repos/django/django",
        )
        self.assertFalse(kwargs["allow_redirects"])
        self.assertIn("timeout", kwargs)

    def test_invalid_api_endpoint(self):
        with self.assertRaises(GitHubAPIError):
            github_get("//example.com/secret")

    @patch("projects.github_api.requests.get")
    def test_repository_not_found(self, mock_get):
        mock_get.return_value = mock_response(status=404)

        with self.assertRaises(GitHubNotFoundError):
            github_get("/repos/django/missing")

    @patch("projects.github_api.requests.get")
    def test_rate_limit(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            headers={"X-RateLimit-Remaining": "0"},
        )

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

    @patch("projects.github_api.requests.get")
    def test_rate_limit_message(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            text="API rate limit exceeded for this account.",
        )

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

    @patch("projects.github_api.requests.get")
    def test_secondary_rate_limit_message(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            text="You have exceeded a secondary rate limit.",
        )

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

    @patch("projects.github_api.requests.get")
    def test_abuse_detection_message(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            text="Request blocked by abuse detection.",
        )

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

    @patch("projects.github_api.requests.get")
    def test_retry_after_header_indicates_rate_limit(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            headers={"Retry-After": "60"},
        )

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

        self.assertEqual(mock_get.call_count, 1)

    @patch("projects.github_api.requests.get")
    def test_http_429_is_rate_limited(self, mock_get):
        mock_get.return_value = mock_response(status=429)

        with self.assertRaises(GitHubRateLimitError):
            github_get("/repos/django/django")

    @patch("projects.github_api.requests.get")
    def test_plain_403_is_permission_error(self, mock_get):
        mock_get.return_value = mock_response(
            status=403,
            text="Resource not accessible by integration",
        )

        with self.assertRaises(GitHubAPIError) as caught:
            github_get("/repos/django/django")

        self.assertNotIsInstance(
            caught.exception,
            GitHubRateLimitError,
        )
        self.assertEqual(
            str(caught.exception),
            "GitHub denied access to this resource.",
        )

    @patch("projects.github_api.requests.get")
    def test_rate_limit_text_on_success_is_not_an_error(self, mock_get):
        mock_get.return_value = mock_response(
            status=200,
            data={"description": "How to avoid rate limits"},
            text="rate limit",
        )

        self.assertEqual(
            github_get("/repos/django/django"),
            {"description": "How to avoid rate limits"},
        )

    @patch("projects.github_api.requests.get")
    def test_connection_timeout(self, mock_get):
        mock_get.side_effect = requests.Timeout()

        with self.assertRaises(GitHubAPIError):
            github_get("/repos/django/django")

    @patch("projects.github_api.github_get")
    def test_repository_details(self, mock_get):
        mock_get.return_value = {
            "name": "django",
            "full_name": "django/django",
            "description": "Django framework",
            "html_url": REPOSITORY_URL,
            "language": "Python",
            "stargazers_count": 100,
            "forks_count": 20,
            "open_issues_count": 5,
            "default_branch": "main",
            "updated_at": "2026-11-17T00:00:00Z",
            "private": False,
        }

        result = get_repository_details(REPOSITORY_URL)

        self.assertEqual(result["full_name"], "django/django")
        self.assertEqual(result["stars"], 100)
        self.assertEqual(result["language"], "Python")
        self.assertEqual(result["visibility"], "public")

    @patch("projects.github_api.github_get")
    def test_private_repository_rejected(self, mock_get):
        mock_get.return_value = {
            "name": "private-repo",
            "private": True,
        }

        with self.assertRaises(GitHubNotFoundError):
            get_repository_details(REPOSITORY_URL)

    @patch("projects.github_api.github_get")
    def test_branches(self, mock_get):
        mock_get.return_value = [
            {"name": "main", "protected": True},
            {"name": "develop", "protected": False},
        ]

        branches = get_repository_branches(REPOSITORY_URL)

        self.assertEqual(len(branches), 2)
        self.assertEqual(branches[0]["name"], "main")
        self.assertTrue(branches[0]["protected"])

    @patch("projects.github_api.github_get")
    def test_commits(self, mock_get):
        mock_get.return_value = [
            {
                "sha": "abc123",
                "html_url": (
                    "https://github.com/django/django/commit/abc123"
                ),
                "commit": {
                    "message": "Fix issue",
                    "author": {
                        "name": "Developer",
                        "date": "2026-11-17T00:00:00Z",
                    },
                },
            }
        ]

        commits = get_repository_commits(REPOSITORY_URL)

        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["sha"], "abc123")
        self.assertEqual(commits[0]["author"], "Developer")

    @patch("projects.github_api.github_get")
    def test_commits_skip_non_dictionary_commit_payloads(self, mock_get):
        mock_get.return_value = [
            {"sha": "bad", "commit": "unexpected"},
            {"sha": "also-bad", "commit": ["unexpected"]},
            {"sha": "valid", "commit": {"message": "Valid", "author": {}}},
        ]

        commits = get_repository_commits(REPOSITORY_URL)

        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["sha"], "valid")

    @patch("projects.github_api.github_get")
    def test_commits_handle_non_dictionary_author(self, mock_get):
        mock_get.return_value = [
            {"sha": "abc123", "commit": {"message": "Fix", "author": "unknown"}}
        ]

        commits = get_repository_commits(REPOSITORY_URL)

        self.assertEqual(commits[0]["message"], "Fix")
        self.assertIsNone(commits[0]["author"])
        self.assertIsNone(commits[0]["date"])

    @patch("projects.github_api.github_get")
    def test_commits_handle_non_string_message(self, mock_get):
        mock_get.return_value = [
            {"sha": "abc123", "commit": {"message": ["unexpected"], "author": {}}}
        ]

        commits = get_repository_commits(REPOSITORY_URL)

        self.assertEqual(commits[0]["message"], "")

    @patch("projects.github_api.github_get")
    def test_commits_skip_non_dictionary_list_entries(self, mock_get):
        mock_get.return_value = [None, "unexpected", 7, {"sha": "abc123", "commit": {}}]

        commits = get_repository_commits(REPOSITORY_URL)

        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["sha"], "abc123")

    @patch("projects.github_api.github_get")
    def test_commits_reject_non_list_response(self, mock_get):
        mock_get.return_value = {"message": "unexpected"}

        with self.assertRaises(GitHubAPIError):
            get_repository_commits(REPOSITORY_URL)

    @patch("projects.github_api.github_get")
    def test_issues_exclude_pull_requests(self, mock_get):
        mock_get.return_value = [
            {"number": 1, "title": "Bug"},
            {
                "number": 2,
                "title": "PR",
                "pull_request": {"url": "example"},
            },
        ]

        issues = get_repository_issues(REPOSITORY_URL)

        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["title"], "Bug")

    @patch("projects.github_api.github_get")
    def test_pull_requests(self, mock_get):
        mock_get.return_value = [
            {
                "number": 10,
                "title": "Improve documentation",
                "html_url": (
                    "https://github.com/django/django/pull/10"
                ),
            }
        ]

        pull_requests = get_repository_pull_requests(
            REPOSITORY_URL
        )

        self.assertEqual(len(pull_requests), 1)
        self.assertEqual(pull_requests[0]["number"], 10)

    @patch("projects.github_api.get_repository_details")
    @patch("projects.github_api.get_repository_branches")
    @patch("projects.github_api.get_repository_commits")
    @patch("projects.github_api.get_repository_issues")
    @patch("projects.github_api.get_repository_pull_requests")
    def test_overview_handles_partial_failure(
        self,
        mock_pulls,
        mock_issues,
        mock_commits,
        mock_branches,
        mock_details,
    ):
        mock_details.return_value = {
            "full_name": "django/django"
        }
        mock_branches.return_value = [{"name": "main"}]
        mock_commits.side_effect = GitHubRateLimitError(
            "Rate limit reached"
        )
        mock_issues.return_value = []
        mock_pulls.return_value = []

        overview = get_repository_overview(REPOSITORY_URL)

        self.assertEqual(
            overview["details"]["full_name"],
            "django/django",
        )
        self.assertEqual(len(overview["branches"]), 1)
        self.assertEqual(overview["commits"], [])
        self.assertEqual(len(overview["warnings"]), 1)
