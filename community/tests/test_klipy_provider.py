import json
import os

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from community.klipy import (
    KlipyUnavailable,
    customer_identifier,
    fetch_gifs,
    get_api_key,
    issue_selection_token,
    normalize_results,
    validate_klipy_url,
    verify_selection_token,
)


SMALL = "https://static.klipy.com/example/small.gif"
MEDIUM = "https://static.klipy.com/example/medium.gif"


def make_user(pk=1):
    return SimpleNamespace(
        pk=pk,
        is_authenticated=True,
        is_active=True,
    )


def make_payload():
    return {
        "result": True,
        "data": {
            "data": [{
                "title": "Example GIF",
                "file": {
                    "xs": {
                        "gif": {"url": SMALL},
                    },
                    "md": {
                        "gif": {"url": MEDIUM},
                    },
                },
            }],
        },
    }


class KlipyProviderTests(SimpleTestCase):

    def setUp(self):
        self.user = make_user()

    def test_missing_key(self):
        with patch.dict(
            os.environ,
            {"DECODE_KLIPY_API_KEY": ""},
        ):
            with self.assertRaises(KlipyUnavailable):
                get_api_key()

    def test_invalid_key(self):
        with patch.dict(
            os.environ,
            {"DECODE_KLIPY_API_KEY": "../invalid"},
        ):
            with self.assertRaises(KlipyUnavailable):
                get_api_key()

    def test_customer_identifier_is_stable(self):
        first = customer_identifier(self.user)
        second = customer_identifier(self.user)

        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_customer_identifier_is_user_specific(self):
        self.assertNotEqual(
            customer_identifier(self.user),
            customer_identifier(make_user(2)),
        )

    def test_inactive_user_rejected(self):
        self.user.is_active = False

        with self.assertRaises(ValidationError):
            customer_identifier(self.user)

    def test_klipy_url_allowed(self):
        self.assertEqual(
            validate_klipy_url(MEDIUM),
            MEDIUM,
        )

    def test_other_provider_rejected(self):
        with self.assertRaises(ValidationError):
            validate_klipy_url(
                "https://media.tenor.com/example/test.gif"
            )

    def test_selection_token_valid(self):
        token = issue_selection_token(
            user=self.user,
            gif_url=MEDIUM,
        )

        self.assertEqual(
            verify_selection_token(
                user=self.user,
                gif_url=MEDIUM,
                token=token,
            ),
            MEDIUM,
        )

    def test_selection_token_wrong_user(self):
        token = issue_selection_token(
            user=self.user,
            gif_url=MEDIUM,
        )

        with self.assertRaises(ValidationError):
            verify_selection_token(
                user=make_user(2),
                gif_url=MEDIUM,
                token=token,
            )

    def test_selection_token_wrong_url(self):
        token = issue_selection_token(
            user=self.user,
            gif_url=MEDIUM,
        )

        with self.assertRaises(ValidationError):
            verify_selection_token(
                user=self.user,
                gif_url=SMALL,
                token=token,
            )

    def test_selection_token_tampered(self):
        token = issue_selection_token(
            user=self.user,
            gif_url=MEDIUM,
        )

        with self.assertRaises(ValidationError):
            verify_selection_token(
                user=self.user,
                gif_url=MEDIUM,
                token=token + "invalid",
            )

    def test_selection_token_expired(self):
        with patch(
            "django.core.signing.time.time",
            return_value=1000,
        ):
            token = issue_selection_token(
                user=self.user,
                gif_url=MEDIUM,
            )

        with patch(
            "django.core.signing.time.time",
            return_value=1901,
        ):
            with self.assertRaises(ValidationError):
                verify_selection_token(
                    user=self.user,
                    gif_url=MEDIUM,
                    token=token,
                )

    def test_missing_selection_token(self):
        with self.assertRaises(ValidationError):
            verify_selection_token(
                user=self.user,
                gif_url=MEDIUM,
                token=None,
            )

    def test_result_normalization(self):
        results = normalize_results(
            payload=make_payload(),
            user=self.user,
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["preview_url"], SMALL)
        self.assertEqual(results[0]["gif_url"], MEDIUM)

        verify_selection_token(
            user=self.user,
            gif_url=MEDIUM,
            token=results[0]["selection_token"],
        )

    def test_duplicate_results_removed(self):
        payload = make_payload()
        payload["data"]["data"] *= 4

        results = normalize_results(
            payload=payload,
            user=self.user,
        )

        self.assertEqual(len(results), 1)

    def test_invalid_media_filtered(self):
        payload = make_payload()

        payload["data"]["data"][0]["file"] = {
            "md": {
                "gif": {
                    "url": "https://example.org/test.gif"
                }
            }
        }

        self.assertEqual(
            normalize_results(
                payload=payload,
                user=self.user,
            ),
            [],
        )

    def test_invalid_response_rejected(self):
        with self.assertRaises(KlipyUnavailable):
            normalize_results(
                payload={"result": False},
                user=self.user,
            )

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValidationError):
            fetch_gifs(
                user=self.user,
                mode="../invalid",
            )

    def test_empty_search_rejected(self):
        with self.assertRaises(ValidationError):
            fetch_gifs(
                user=self.user,
                mode="search",
                query="",
            )

    def test_long_search_rejected(self):
        with self.assertRaises(ValidationError):
            fetch_gifs(
                user=self.user,
                mode="search",
                query="a" * 81,
            )

    @patch("community.klipy.requests.get")
    @patch("community.klipy.get_api_key")
    def test_search_request(self, key, get):
        key.return_value = "fake-test-key"

        remote = MagicMock()
        remote.status_code = 200

        remote.headers = {
            "Content-Type": "application/json"
        }

        remote.iter_content.return_value = [
            json.dumps(make_payload()).encode("utf-8")
        ]

        get.return_value.__enter__.return_value = remote

        results = fetch_gifs(
            user=self.user,
            mode="search",
            query="hello",
        )

        self.assertEqual(len(results), 1)

        kwargs = get.call_args.kwargs

        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(kwargs["stream"])

        self.assertEqual(
            kwargs["params"]["content_filter"],
            "high",
        )

        self.assertEqual(kwargs["params"]["q"], "hello")

        self.assertEqual(
            kwargs["params"]["per_page"],
            8,
        )

    @patch("community.klipy.requests.get")
    @patch("community.klipy.get_api_key")
    def test_network_failure_sanitized(self, key, get):
        key.return_value = "fake-test-key"

        get.side_effect = requests.Timeout(
            "Sensitive fake-test-key"
        )

        with self.assertRaises(KlipyUnavailable) as error:
            fetch_gifs(user=self.user)

        self.assertNotIn(
            "fake-test-key",
            str(error.exception),
        )

    @patch("community.klipy.requests.get")
    @patch("community.klipy.get_api_key")
    def test_redirect_rejected(self, key, get):
        key.return_value = "fake-test-key"

        remote = MagicMock()
        remote.status_code = 302

        get.return_value.__enter__.return_value = remote

        with self.assertRaises(KlipyUnavailable):
            fetch_gifs(user=self.user)

    @patch("community.klipy.requests.get")
    @patch("community.klipy.get_api_key")
    def test_oversized_response_rejected(self, key, get):
        key.return_value = "fake-test-key"

        remote = MagicMock()
        remote.status_code = 200

        remote.headers = {
            "Content-Type": "application/json"
        }

        remote.iter_content.return_value = [
            b"x" * 1_000_001
        ]

        get.return_value.__enter__.return_value = remote

        with self.assertRaises(KlipyUnavailable):
            fetch_gifs(user=self.user)
