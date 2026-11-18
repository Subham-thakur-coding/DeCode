
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from .services import GitHubAPIError, github_api_get
from .tests import mock_github_response


@override_settings(
    GITHUB_API_CACHE_TTL={
        "repositories": 300,
        "details": 300,
        "branches": 120,
        "commits": 60,
        "issues": 120,
        "pull_requests": 120,
    }
)
class GitHubCacheTests(SimpleTestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @patch("github_integration.services.urlopen")
    def test_repeated_request_uses_cache(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response(
            {"name": "sample-project"}
        )

        first = github_api_get(
            "repos/sampledev/sample-project"
        )
        second = github_api_get(
            "repos/sampledev/sample-project"
        )

        self.assertEqual(first, second)
        mocked_urlopen.assert_called_once()

    @patch("github_integration.services.urlopen")
    def test_different_repositories_have_separate_keys(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.side_effect = [
            mock_github_response({"name": "project-one"}),
            mock_github_response({"name": "project-two"}),
        ]

        first = github_api_get(
            "repos/sampledev/project-one"
        )
        second = github_api_get(
            "repos/sampledev/project-two"
        )

        self.assertEqual(first["name"], "project-one")
        self.assertEqual(second["name"], "project-two")
        self.assertEqual(mocked_urlopen.call_count, 2)

    @patch("github_integration.services.urlopen")
    def test_query_parameters_create_separate_keys(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.side_effect = [
            mock_github_response([{"number": 1}]),
            mock_github_response([{"number": 2}]),
        ]

        first = github_api_get(
            "repos/sampledev/sample-project/issues",
            {"state": "open"},
        )
        second = github_api_get(
            "repos/sampledev/sample-project/issues",
            {"state": "closed"},
        )

        self.assertEqual(first[0]["number"], 1)
        self.assertEqual(second[0]["number"], 2)
        self.assertEqual(mocked_urlopen.call_count, 2)

    @patch("github_integration.services.urlopen")
    def test_empty_list_is_cached(self, mocked_urlopen):
        mocked_urlopen.return_value = mock_github_response([])

        first = github_api_get(
            "repos/sampledev/sample-project/issues"
        )
        second = github_api_get(
            "repos/sampledev/sample-project/issues"
        )

        self.assertEqual(first, [])
        self.assertEqual(second, [])
        mocked_urlopen.assert_called_once()

    @patch("github_integration.services.urlopen")
    def test_expired_entry_is_fetched_again(
        self,
        mocked_urlopen,
    ):
        mocked_urlopen.side_effect = [
            mock_github_response({"name": "first"}),
            mock_github_response({"name": "updated"}),
        ]

        endpoint = "repos/sampledev/sample-project"

        first = github_api_get(endpoint)

        # Clearing the cache simulates an expired or evicted entry.
        cache.clear()

        second = github_api_get(endpoint)

        self.assertEqual(first["name"], "first")
        self.assertEqual(second["name"], "updated")
        self.assertEqual(mocked_urlopen.call_count, 2)

    @patch("github_integration.services.urlopen")
    def test_api_error_is_not_cached(self, mocked_urlopen):
        from urllib.error import URLError

        mocked_urlopen.side_effect = [
            URLError("Connection failed"),
            mock_github_response({"name": "recovered"}),
        ]

        endpoint = "repos/sampledev/sample-project"

        with self.assertRaises(GitHubAPIError):
            github_api_get(endpoint)

        recovered = github_api_get(endpoint)

        self.assertEqual(recovered["name"], "recovered")
        self.assertEqual(mocked_urlopen.call_count, 2)

    @patch("github_integration.services.urlopen")
    def test_invalid_json_is_not_cached(self, mocked_urlopen):
        from .tests import FakeGitHubResponse

        mocked_urlopen.side_effect = [
            FakeGitHubResponse(b"invalid json"),
            mock_github_response({"name": "valid"}),
        ]

        endpoint = "repos/sampledev/sample-project"

        with self.assertRaises(GitHubAPIError):
            github_api_get(endpoint)

        result = github_api_get(endpoint)

        self.assertEqual(result["name"], "valid")
        self.assertEqual(mocked_urlopen.call_count, 2)

    @override_settings(
        GITHUB_API_CACHE_TTL={
            "repositories": 0,
            "details": 0,
            "branches": 0,
            "commits": 0,
            "issues": 0,
            "pull_requests": 0,
        }
    )
    @patch("github_integration.services.urlopen")
    def test_zero_ttl_disables_cache(self, mocked_urlopen):
        mocked_urlopen.side_effect = [
            mock_github_response({"version": 1}),
            mock_github_response({"version": 2}),
        ]

        endpoint = "repos/sampledev/sample-project"

        first = github_api_get(endpoint)
        second = github_api_get(endpoint)

        self.assertEqual(first["version"], 1)
        self.assertEqual(second["version"], 2)
        self.assertEqual(mocked_urlopen.call_count, 2)
