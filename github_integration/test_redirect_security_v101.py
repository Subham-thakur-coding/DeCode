from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from django.test import SimpleTestCase, override_settings

from .services import GitHubAPIError, github_api_get, _NoGitHubRedirects


class GitHubRedirectSecurityV101Tests(SimpleTestCase):
    def test_cross_host_redirect_is_refused(self):
        handler = _NoGitHubRedirects()
        request = Request("https://api.github.com/users/example")

        self.assertIsNone(
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {"Location": "https://example.com/private"},
                "https://example.com/private",
            )
        )

    def test_https_to_http_redirect_is_refused(self):
        handler = _NoGitHubRedirects()
        request = Request("https://api.github.com/users/example")

        self.assertIsNone(
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {"Location": "http://api.github.com/users/example"},
                "http://api.github.com/users/example",
            )
        )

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
    def test_redirect_response_is_an_api_error(self, mocked_urlopen):
        mocked_urlopen.side_effect = HTTPError(
            "https://api.github.com/users/example",
            302,
            "Found",
            {"Location": "https://example.com"},
            BytesIO(b""),
        )

        with self.assertRaises(GitHubAPIError):
            github_api_get("users/example")
