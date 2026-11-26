
import json

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from community.klipy import (
    KlipyUnavailable,
    MAX_RESPONSE_BYTES,
    MAX_RESPONSE_ELAPSED_SECONDS,
    fetch_gifs,
)


class KlipySafeguardTests(SimpleTestCase):

    def setUp(self):

        self.user = SimpleNamespace(
            pk=1,
            is_authenticated=True,
            is_active=True,
        )

        key = patch(
            "community.klipy.get_api_key",
            return_value="fake-qa-key",
        )

        key.start()
        self.addCleanup(key.stop)

        self.response = MagicMock()

        self.response.__enter__.return_value = (
            self.response
        )

        self.response.status_code = 200

        self.response.headers = {
            "Content-Type": "application/json",
        }

        http = patch(
            "community.klipy.requests.get",
            return_value=self.response,
        )

        self.http = http.start()
        self.addCleanup(http.stop)

    def fetch(self):

        return fetch_gifs(
            user=self.user,
            mode="trending",
        )

    def test_valid_bounded_response(self):

        self.response.iter_content.return_value = [
            json.dumps({
                "result": True,
                "data": {"data": []},
            }).encode("utf-8")
        ]

        self.assertEqual(self.fetch(), [])

        self.response.__exit__.assert_called_once()

    def test_deep_provider_json_rejected(self):

        self.response.iter_content.return_value = [
            b"[" * 100 + b"0" + b"]" * 100
        ]

        with self.assertRaises(KlipyUnavailable):
            self.fetch()

        self.response.__exit__.assert_called_once()

    def test_response_size_limit(self):

        self.response.iter_content.return_value = [
            b"x" * MAX_RESPONSE_BYTES,
            b"x",
        ]

        with self.assertRaises(KlipyUnavailable):
            self.fetch()

        self.response.__exit__.assert_called_once()

    def test_slow_response_headers_rejected(self):

        with patch(
            "community.klipy.time.monotonic",
            side_effect=[
                0,
                MAX_RESPONSE_ELAPSED_SECONDS + 1,
            ],
        ):
            with self.assertRaises(KlipyUnavailable):
                self.fetch()

        self.response.iter_content.assert_not_called()

    def test_slow_response_body_rejected(self):

        self.response.iter_content.return_value = [
            b"{}",
        ]

        with patch(
            "community.klipy.time.monotonic",
            side_effect=[
                0,
                1,
                MAX_RESPONSE_ELAPSED_SECONDS + 1,
            ],
        ):
            with self.assertRaises(KlipyUnavailable):
                self.fetch()

        self.response.__exit__.assert_called_once()

    def test_invalid_utf8_response_rejected(self):

        self.response.iter_content.return_value = [
            bytes([255, 254]),
        ]

        with self.assertRaises(KlipyUnavailable):
            self.fetch()

    def test_provider_redirect_not_followed(self):

        self.response.status_code = 302

        with self.assertRaises(KlipyUnavailable):
            self.fetch()

        self.assertIs(
            self.http.call_args.kwargs["allow_redirects"],
            False,
        )
