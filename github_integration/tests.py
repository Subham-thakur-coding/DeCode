
import json

from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from allauth.socialaccount.models import SocialAccount

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import resolve, reverse

from .services import (
    GitHubAPIError,
    get_public_repositories,
    get_repository_branches,
    get_repository_commits,
    get_repository_details,
    get_repository_issues,
    get_repository_pull_requests,
)

from .views import (
    get_linked_github_username,
    get_safe_external_url,
    github_dashboard,
    repository_details,
)


# ==========================================================
# TEST HELPERS
# ==========================================================

class FakeGitHubResponse:

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, size=-1):
        return self.payload[:size]


def mock_github_response(data):
    return FakeGitHubResponse(
        json.dumps(data).encode("utf-8")
    )


def sample_repository():
    return {
        "name": "sample-project",
        "full_name": "sampledev/sample-project",
        "description": "Example repository",
        "url": "https://github.com/sampledev/sample-project",
        "homepage": "https://example.com",
        "language": "Python",
        "stars": 12,
        "forks": 3,
        "watchers": 2,
        "open_issues": 1,
        "default_branch": "main",
        "archived": False,
        "fork": False,
        "private": False,
    }


def sample_issue():
    return {
        "number": 15,
        "title": "Fix login error",
        "state": "open",
        "author": "contributor",
        "labels": ["bug", "authentication"],
        "created_at": "2026-11-18T10:00:00Z",
        "updated_at": "2026-11-18T11:00:00Z",
        "closed_at": None,
        "comments": 3,
        "url": (
            "https://github.com/"
            "sampledev/sample-project/issues/15"
        ),
    }


def sample_pull_request():
    return {
        "number": 21,
        "title": "Improve authentication",
        "state": "merged",
        "draft": False,
        "author": "contributor",
        "head_branch": "feature/auth",
        "base_branch": "main",
        "created_at": "2026-11-18T10:00:00Z",
        "updated_at": "2026-11-18T12:00:00Z",
        "closed_at": "2026-11-18T12:00:00Z",
        "merged_at": "2026-11-18T12:00:00Z",
        "url": (
            "https://github.com/"
            "sampledev/sample-project/pull/21"
        ),
    }


# ==========================================================
# CACHE ISOLATION
# ==========================================================

# Disable caching for tests that mock individual GitHub API
# responses. Dedicated caching tests live in test_cache.py.

NO_GITHUB_CACHE = {
    "repositories": 0,
    "details": 0,
    "branches": 0,
    "commits": 0,
    "issues": 0,
    "pull_requests": 0,
}


# ==========================================================
# ROUTING TESTS
# ==========================================================

class GitHubIntegrationRoutingTests(SimpleTestCase):

    def test_dashboard_url_resolves(self):
        url = reverse("github_integration:dashboard")

        self.assertEqual(url, "/github/")
        self.assertEqual(
            resolve(url).func,
            github_dashboard,
        )

    def test_repository_details_url_resolves(self):
        url = reverse(
            "github_integration:repository_details",
            kwargs={"repository": "sample-project"},
        )

        self.assertEqual(
            url,
            "/github/repository/sample-project/",
        )

        self.assertEqual(
            resolve(url).func,
            repository_details,
        )

    def test_dashboard_requires_authentication(self):
        response = self.client.get(
            reverse("github_integration:dashboard")
        )

        self.assertEqual(response.status_code, 302)

    def test_repository_details_requires_authentication(self):
        response = self.client.get(
            reverse(
                "github_integration:repository_details",
                kwargs={"repository": "sample-project"},
            )
        )

        self.assertEqual(response.status_code, 302)


# ==========================================================
# URL SAFETY TESTS
# ==========================================================

class GitHubURLSafetyTests(SimpleTestCase):

    def test_https_url_allowed(self):
        self.assertEqual(
            get_safe_external_url(
                "https://example.com/project"
            ),
            "https://example.com/project",
        )

    def test_http_url_allowed(self):
        self.assertEqual(
            get_safe_external_url(
                "http://example.com"
            ),
            "http://example.com",
        )

    def test_javascript_url_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "javascript:alert(1)"
            ),
            "",
        )

    def test_data_url_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "data:text/html,hello"
            ),
            "",
        )

    def test_relative_url_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "/internal/path"
            ),
            "",
        )

    def test_missing_hostname_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "https:///missing-host"
            ),
            "",
        )

    def test_embedded_credentials_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "https://user:password@example.com"
            ),
            "",
        )

    def test_control_characters_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "https://example.com/\nunsafe"
            ),
            "",
        )

    def test_invalid_port_rejected(self):
        self.assertEqual(
            get_safe_external_url(
                "https://example.com:invalid"
            ),
            "",
        )

    def test_none_rejected(self):
        self.assertEqual(
            get_safe_external_url(None),
            "",
        )


# ==========================================================
# GITHUB API SERVICE TESTS
# ==========================================================

@override_settings(GITHUB_API_CACHE_TTL=NO_GITHUB_CACHE)
class GitHubAPIServiceTests(SimpleTestCase):

    @patch("github_integration.services.urlopen")
    def test_public_repositories(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            [
                {
                    "name": "sample-project",
                    "full_name": "sampledev/sample-project",
                    "description": "Example repository",
                    "language": "Python",
                    "stargazers_count": 12,
                    "forks_count": 3,
                    "private": False,
                    "owner": {"login": "sampledev"},
                }
            ]
        )

        repositories = get_public_repositories(
            "sampledev"
        )

        self.assertEqual(len(repositories), 1)
        self.assertEqual(
            repositories[0]["name"],
            "sample-project",
        )
        self.assertEqual(
            repositories[0]["stars"],
            12,
        )

    @patch("github_integration.services.urlopen")
    def test_invalid_username_rejected(self, mocked_urlopen):
        with self.assertRaises(GitHubAPIError):
            get_public_repositories("../admin")

        mocked_urlopen.assert_not_called()

    @patch("github_integration.services.urlopen")
    def test_rate_limit_error(self, mocked_urlopen):
        mocked_urlopen.side_effect = HTTPError(
            url="https://api.github.com",
            code=403,
            msg="Forbidden",
            hdrs={},
            fp=BytesIO(b""),
        )

        with self.assertRaises(GitHubAPIError):
            get_public_repositories("sampledev")

    @patch("github_integration.services.urlopen")
    def test_network_error(self, mocked_urlopen):
        mocked_urlopen.side_effect = URLError(
            "Connection failed"
        )

        with self.assertRaises(GitHubAPIError):
            get_public_repositories("sampledev")

    @patch("github_integration.services.urlopen")
    def test_invalid_json(self, mocked_urlopen):
        mocked_urlopen.return_value = FakeGitHubResponse(
            b"not valid json"
        )

        with self.assertRaises(GitHubAPIError):
            get_public_repositories("sampledev")

    @patch("github_integration.services.urlopen")
    def test_repository_details(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            {
                "name": "sample-project",
                "full_name": "sampledev/sample-project",
                "description": "Example project",
                "private": False,
                "owner": {"login": "sampledev"},
                "language": "Python",
                "stargazers_count": 10,
                "forks_count": 2,
                "default_branch": "main",
            }
        )

        repository = get_repository_details(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(
            repository["name"],
            "sample-project",
        )
        self.assertEqual(
            repository["default_branch"],
            "main",
        )
        self.assertEqual(
            repository["stars"],
            10,
        )

    @patch("github_integration.services.urlopen")
    def test_private_repository_rejected(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            {
                "name": "private-project",
                "private": True,
                "owner": {"login": "sampledev"},
            }
        )

        with self.assertRaises(GitHubAPIError):
            get_repository_details(
                "sampledev",
                "private-project",
            )

    @patch("github_integration.services.urlopen")
    def test_repository_owner_mismatch(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            {
                "name": "sample-project",
                "private": False,
                "owner": {"login": "anotherdev"},
            }
        )

        with self.assertRaises(GitHubAPIError):
            get_repository_details(
                "sampledev",
                "sample-project",
            )

    @patch("github_integration.services.urlopen")
    def test_repository_branches(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            [
                {
                    "name": "main",
                    "protected": True,
                    "commit": {"sha": "a" * 40},
                },
                {
                    "name": "development",
                    "protected": False,
                    "commit": {"sha": "b" * 40},
                },
            ]
        )

        branches = get_repository_branches(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(branches), 2)
        self.assertEqual(
            branches[0]["name"],
            "main",
        )
        self.assertTrue(
            branches[0]["protected"]
        )

    @patch("github_integration.services.urlopen")
    def test_repository_commits(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            [
                {
                    "sha": "a" * 40,
                    "commit": {
                        "message": "Add feature\nMore details",
                        "author": {
                            "name": "Developer",
                            "date": "2026-11-18T10:00:00Z",
                        },
                    },
                }
            ]
        )

        commits = get_repository_commits(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(commits), 1)
        self.assertEqual(
            commits[0]["message"],
            "Add feature",
        )
        self.assertEqual(
            commits[0]["short_sha"],
            "aaaaaaa",
        )

    @patch("github_integration.services.urlopen")
    def test_invalid_repository_name(self, mocked_urlopen):
        with self.assertRaises(GitHubAPIError):
            get_repository_details(
                "sampledev",
                "../secret",
            )

        mocked_urlopen.assert_not_called()


# ==========================================================
# GITHUB ISSUES SERVICE TESTS
# ==========================================================

@override_settings(GITHUB_API_CACHE_TTL=NO_GITHUB_CACHE)
class GitHubIssuesServiceTests(SimpleTestCase):

    @patch("github_integration.services.urlopen")
    def test_issues_exclude_pull_requests(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            [
                {
                    "number": 15,
                    "title": "Fix login error",
                    "state": "open",
                    "user": {"login": "contributor"},
                    "labels": [
                        {"name": "bug"},
                        {"name": "authentication"},
                    ],
                    "comments": 3,
                },
                {
                    "number": 16,
                    "title": "Pull request in issues endpoint",
                    "state": "open",
                    "pull_request": {
                        "url": "https://api.github.com/example"
                    },
                },
                {
                    "number": 17,
                    "title": "Resolved issue",
                    "state": "closed",
                    "user": {"login": "maintainer"},
                    "labels": [],
                },
            ]
        )

        issues = get_repository_issues(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(issues), 2)
        self.assertEqual(issues[0]["number"], 15)
        self.assertEqual(issues[0]["state"], "open")
        self.assertEqual(
            issues[0]["labels"],
            ["bug", "authentication"],
        )
        self.assertEqual(issues[1]["state"], "closed")
        self.assertEqual(
            issues[0]["url"],
            "https://github.com/sampledev/sample-project/issues/15",
        )

        request = mocked_urlopen.call_args.args[0]
        self.assertIn("/issues?", request.full_url)
        self.assertIn("state=all", request.full_url)

    @patch("github_integration.services.urlopen")
    def test_issues_invalid_entries_are_skipped(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.return_value = mock_github_response(
            [
                None,
                {"number": True, "title": "Invalid", "state": "open"},
                {"number": -1, "title": "Invalid", "state": "open"},
                {"number": 2, "title": None, "state": "open"},
                {"number": 3, "title": "Invalid", "state": "pending"},
                {
                    "number": 4,
                    "title": "Valid issue",
                    "state": "open",
                    "user": None,
                    "labels": ["invalid", {"name": "valid"}],
                },
            ]
        )

        issues = get_repository_issues(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["number"], 4)
        self.assertEqual(issues[0]["author"], "Unknown")
        self.assertEqual(issues[0]["labels"], ["valid"])

    @patch("github_integration.services.urlopen")
    def test_issues_unexpected_response(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            {"message": "Unexpected"}
        )

        with self.assertRaises(GitHubAPIError):
            get_repository_issues(
                "sampledev",
                "sample-project",
            )

    @patch("github_integration.services.urlopen")
    def test_issues_invalid_repository_rejected(
        self,
        mocked_urlopen,
    ):
        with self.assertRaises(GitHubAPIError):
            get_repository_issues(
                "sampledev",
                "../private",
            )

        mocked_urlopen.assert_not_called()


# ==========================================================
# GITHUB PULL REQUEST SERVICE TESTS
# ==========================================================

@override_settings(GITHUB_API_CACHE_TTL=NO_GITHUB_CACHE)
class GitHubPullRequestsServiceTests(SimpleTestCase):

    @patch("github_integration.services.urlopen")
    def test_pull_request_states(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            [
                {
                    "number": 21,
                    "title": "Merged feature",
                    "state": "closed",
                    "merged_at": "2026-11-18T12:00:00Z",
                    "draft": False,
                    "user": {"login": "contributor"},
                    "head": {"ref": "feature/auth"},
                    "base": {"ref": "main"},
                },
                {
                    "number": 22,
                    "title": "Open feature",
                    "state": "open",
                    "merged_at": None,
                    "draft": True,
                },
                {
                    "number": 23,
                    "title": "Rejected feature",
                    "state": "closed",
                    "merged_at": None,
                },
            ]
        )

        pull_requests = get_repository_pull_requests(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(pull_requests), 3)
        self.assertEqual(
            [item["state"] for item in pull_requests],
            ["merged", "open", "closed"],
        )
        self.assertEqual(
            pull_requests[0]["head_branch"],
            "feature/auth",
        )
        self.assertEqual(
            pull_requests[0]["base_branch"],
            "main",
        )
        self.assertTrue(pull_requests[1]["draft"])
        self.assertEqual(
            pull_requests[0]["url"],
            "https://github.com/sampledev/sample-project/pull/21",
        )

        request = mocked_urlopen.call_args.args[0]
        self.assertIn("/pulls?", request.full_url)
        self.assertIn("state=all", request.full_url)

    @patch("github_integration.services.urlopen")
    def test_pull_requests_invalid_entries_are_skipped(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.return_value = mock_github_response(
            [
                None,
                {"number": True, "title": "Invalid", "state": "open"},
                {"number": 0, "title": "Invalid", "state": "open"},
                {"number": 2, "title": None, "state": "open"},
                {"number": 3, "title": "Invalid", "state": "unknown"},
                {
                    "number": 4,
                    "title": "Valid PR",
                    "state": "open",
                    "head": None,
                    "base": None,
                    "user": None,
                },
            ]
        )

        pull_requests = get_repository_pull_requests(
            "sampledev",
            "sample-project",
        )

        self.assertEqual(len(pull_requests), 1)
        self.assertEqual(pull_requests[0]["number"], 4)
        self.assertEqual(pull_requests[0]["author"], "Unknown")
        self.assertEqual(pull_requests[0]["head_branch"], "")
        self.assertEqual(pull_requests[0]["base_branch"], "")

    @patch("github_integration.services.urlopen")
    def test_pull_requests_unexpected_response(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.return_value = mock_github_response(
            {"message": "Unexpected"}
        )

        with self.assertRaises(GitHubAPIError):
            get_repository_pull_requests(
                "sampledev",
                "sample-project",
            )

    @patch("github_integration.services.urlopen")
    def test_pull_requests_invalid_username_rejected(
        self,
        mocked_urlopen,
    ):
        with self.assertRaises(GitHubAPIError):
            get_repository_pull_requests(
                "../admin",
                "sample-project",
            )

        mocked_urlopen.assert_not_called()


# ==========================================================
# DASHBOARD TESTS
# ==========================================================

class GitHubDashboardTests(TestCase):

    def setUp(self):
        User = get_user_model()

        self.user = User.objects.create_user(
            email="github-dashboard@example.com",
            password="TestPassword123!",
        )

        self.client.force_login(self.user)

    def link_github(self, username="sampledev"):
        return SocialAccount.objects.create(
            user=self.user,
            provider="github",
            uid="123456",
            extra_data={"login": username},
        )

    def test_no_linked_account(self):
        response = self.client.get(
            reverse("github_integration:dashboard")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Connect your GitHub account",
        )

    @patch("github_integration.views.get_public_repositories")
    def test_linked_account_repositories(self, mocked_service):
        self.link_github()

        mocked_service.return_value = [
            {
                "name": "sample-project",
                "full_name": "sampledev/sample-project",
                "description": "Example repository",
                "url": "https://github.com/sampledev/sample-project",
                "language": "Python",
                "stars": 12,
                "forks": 3,
            }
        ]

        response = self.client.get(
            reverse("github_integration:dashboard")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sample-project")
        self.assertContains(
            response,
            "/github/repository/sample-project/",
        )

        mocked_service.assert_called_once_with(
            "sampledev"
        )

    @patch("github_integration.views.get_public_repositories")
    def test_api_error_is_displayed(self, mocked_service):
        self.link_github()

        mocked_service.side_effect = GitHubAPIError(
            "GitHub is temporarily unavailable."
        )

        response = self.client.get(
            reverse("github_integration:dashboard")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "GitHub is temporarily unavailable.",
        )

    @patch("github_integration.views.get_public_repositories")
    def test_invalid_linked_username_does_not_call_api(
        self,
        mocked_service,
    ):
        self.link_github("../invalid")

        response = self.client.get(
            reverse("github_integration:dashboard")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no valid username")

        mocked_service.assert_not_called()


# ==========================================================
# REPOSITORY VIEW TESTS
# ==========================================================

class GitHubRepositoryViewTests(TestCase):

    def setUp(self):
        User = get_user_model()

        self.user = User.objects.create_user(
            email="repository-owner@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="another-developer@example.com",
            password="TestPassword123!",
        )

        self.url = reverse(
            "github_integration:repository_details",
            kwargs={"repository": "sample-project"},
        )

        self.client.force_login(self.user)

        # Mock Issues and PR services to prevent live API calls.
        issues_patcher = patch(
            "github_integration.views.get_repository_issues",
            return_value=[],
        )
        pull_requests_patcher = patch(
            "github_integration.views.get_repository_pull_requests",
            return_value=[],
        )

        self.mocked_issues = issues_patcher.start()
        self.mocked_pull_requests = pull_requests_patcher.start()

        self.addCleanup(issues_patcher.stop)
        self.addCleanup(pull_requests_patcher.stop)

    def link_github(
        self,
        user=None,
        username="sampledev",
        uid="123456",
    ):
        return SocialAccount.objects.create(
            user=user or self.user,
            provider="github",
            uid=uid,
            extra_data={"login": username},
        )

    @patch("github_integration.views.get_repository_details")
    def test_no_linked_github_account(
        self,
        mocked_details,
    ):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_details.assert_not_called()
        self.mocked_issues.assert_not_called()
        self.mocked_pull_requests.assert_not_called()

    @patch("github_integration.views.get_repository_details")
    def test_other_users_github_account_is_not_used(
        self,
        mocked_details,
    ):
        self.link_github(
            user=self.other_user,
            username="anotherdev",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_details.assert_not_called()

    @patch("github_integration.views.get_repository_details")
    def test_invalid_linked_username_rejected(
        self,
        mocked_details,
    ):
        self.link_github(username="../invalid")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_details.assert_not_called()

    @patch("github_integration.views.get_repository_details")
    def test_invalid_repository_name_rejected(
        self,
        mocked_details,
    ):
        self.link_github()

        url = reverse(
            "github_integration:repository_details",
            kwargs={"repository": ".."},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)
        mocked_details.assert_not_called()

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_repository_details_load(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = [
            {
                "name": "main",
                "protected": True,
                "commit_sha": "a" * 40,
            }
        ]
        mocked_commits.return_value = [
            {
                "sha": "a" * 40,
                "short_sha": "aaaaaaa",
                "message": "Initial commit",
                "author": "Developer",
                "date": "2026-11-18T10:00:00Z",
                "url": (
                    "https://github.com/"
                    "sampledev/sample-project/commit/"
                    + "a" * 40
                ),
            }
        ]

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sample-project")
        self.assertContains(response, "Initial commit")
        self.assertContains(response, "main")
        self.assertContains(response, "GitHub Issues")
        self.assertContains(response, "Pull Requests")

        mocked_details.assert_called_once_with(
            "sampledev",
            "sample-project",
        )
        mocked_branches.assert_called_once_with(
            "sampledev",
            "sample-project",
        )
        mocked_commits.assert_called_once_with(
            "sampledev",
            "sample-project",
        )
        self.mocked_issues.assert_called_once_with(
            "sampledev",
            "sample-project",
        )
        self.mocked_pull_requests.assert_called_once_with(
            "sampledev",
            "sample-project",
        )

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_repository_error_stops_secondary_requests(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.side_effect = GitHubAPIError(
            "Repository not found."
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Repository not found.")

        mocked_branches.assert_not_called()
        mocked_commits.assert_not_called()
        self.mocked_issues.assert_not_called()
        self.mocked_pull_requests.assert_not_called()

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_branch_failure_does_not_hide_commits(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()

        mocked_branches.side_effect = GitHubAPIError(
            "Branches unavailable."
        )

        mocked_commits.return_value = [
            {
                "sha": "a" * 40,
                "short_sha": "aaaaaaa",
                "message": "Working commit",
                "author": "Developer",
                "date": None,
                "url": "https://github.com/example",
            }
        ]

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Branches unavailable.",
        )
        self.assertContains(response, "Working commit")

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_commit_failure_does_not_hide_branches(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()

        mocked_branches.return_value = [
            {
                "name": "development",
                "protected": False,
                "commit_sha": "b" * 40,
            }
        ]

        mocked_commits.side_effect = GitHubAPIError(
            "Commits unavailable."
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Commits unavailable.",
        )
        self.assertContains(response, "development")

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_unsafe_homepage_removed(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        repository = sample_repository()
        repository["homepage"] = "javascript:alert(1)"

        mocked_details.return_value = repository
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "javascript:alert(1)",
        )
        self.assertNotContains(
            response,
            "Project homepage",
        )

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_safe_homepage_preserved(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "https://example.com",
        )
        self.assertContains(
            response,
            "Project homepage",
        )

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_current_users_github_identity_used(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github(
            username="sampledev",
            uid="123456",
        )

        self.link_github(
            user=self.other_user,
            username="anotherdev",
            uid="987654",
        )

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        mocked_details.assert_called_once_with(
            "sampledev",
            "sample-project",
        )

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_issues_and_pull_requests_render(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        self.mocked_issues.return_value = [
            sample_issue()
        ]
        self.mocked_pull_requests.return_value = [
            sample_pull_request()
        ]

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fix login error")
        self.assertContains(response, "authentication")
        self.assertContains(response, "/issues/15")
        self.assertContains(
            response,
            "Improve authentication",
        )
        self.assertContains(response, "Merged")
        self.assertContains(response, "feature/auth")
        self.assertContains(response, "/pull/21")

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_issues_failure_does_not_hide_pull_requests(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        self.mocked_issues.side_effect = GitHubAPIError(
            "Issues unavailable."
        )
        self.mocked_pull_requests.return_value = [
            sample_pull_request()
        ]

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Issues unavailable.",
        )
        self.assertContains(
            response,
            "Improve authentication",
        )
        self.mocked_pull_requests.assert_called_once()

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_pull_requests_failure_does_not_hide_issues(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        self.mocked_issues.return_value = [
            sample_issue()
        ]
        self.mocked_pull_requests.side_effect = GitHubAPIError(
            "Pull requests unavailable."
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Pull requests unavailable.",
        )
        self.assertContains(response, "Fix login error")
        self.mocked_issues.assert_called_once()

    @patch("github_integration.views.get_repository_commits")
    @patch("github_integration.views.get_repository_branches")
    @patch("github_integration.views.get_repository_details")
    def test_empty_issues_and_pull_requests(
        self,
        mocked_details,
        mocked_branches,
        mocked_commits,
    ):
        self.link_github()

        mocked_details.return_value = sample_repository()
        mocked_branches.return_value = []
        mocked_commits.return_value = []

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No issues found")
        self.assertContains(
            response,
            "No pull requests found",
        )
