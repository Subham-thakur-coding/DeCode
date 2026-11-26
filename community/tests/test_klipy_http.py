import json

from types import SimpleNamespace
from unittest.mock import patch

from django.db import DatabaseError
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TransactionTestCase
from django.urls import reverse

from community.klipy import KlipyUnavailable
from community.models import GifRateCounter
from community.gif_rate_limits import GLOBAL_KEY
from community.klipy_api import (
    GifRateLimitExceeded,
    consume_request_budget,
    gif_search,
)


class KlipyHTTPTests(TransactionTestCase):

    def setUp(self):

        self.factory = RequestFactory()

        self.user = SimpleNamespace(
            pk=1,
            is_authenticated=True,
            is_active=True,
        )

        self.url = reverse("community:gif_search")

        self.writer = patch(
            "community.klipy_api.require_community_photo_writer",
            return_value=self.user,
        ).start()

        self.provider = patch(
            "community.klipy_api.fetch_gifs",
            return_value=[],
        ).start()

        self.clock = patch(
            "community.gif_rate_limits.time.time",
            return_value=360000,
        ).start()

        self.addCleanup(patch.stopall)

    def request(self, body="mode=trending&query=", user=None):
        request = self.factory.post(
            self.url,
            data=body,
            content_type="application/x-www-form-urlencoded",
        )

        request.user = self.user if user is None else user

        request._dont_enforce_csrf_checks = True

        return gif_search(request)

    def test_trending(self):
        response = self.request()

        self.assertEqual(response.status_code, 200)

        data = json.loads(response.content)

        self.assertTrue(data["success"])
        self.assertEqual(data["provider"], "KLIPY")
        self.assertEqual(data["results"], [])

        self.assertEqual(
            response["Cache-Control"],
            "private, no-store",
        )

        self.provider.assert_called_once_with(
            user=self.user,
            mode="trending",
            query="",
        )

    def test_search(self):
        response = self.request(
            "mode=search&query=hello"
        )

        self.assertEqual(response.status_code, 200)

        self.provider.assert_called_once_with(
            user=self.user,
            mode="search",
            query="hello",
        )

    def test_anonymous_rejected(self):
        user = SimpleNamespace(
            is_authenticated=False,
            is_active=False,
        )

        response = self.request(user=user)

        self.assertEqual(response.status_code, 401)
        self.provider.assert_not_called()

    def test_restricted_user(self):
        self.writer.side_effect = PermissionDenied()

        response = self.request()

        self.assertEqual(response.status_code, 403)
        self.provider.assert_not_called()

    def test_invalid_mode(self):
        response = self.request("mode=invalid")

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_empty_search(self):
        response = self.request("mode=search&query=")

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_duplicate_mode(self):
        response = self.request(
            "mode=search&mode=trending"
        )

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_unexpected_fields(self):
        response = self.request(
            "mode=trending&api_key=invalid"
        )

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_long_query(self):
        response = self.request(
            "mode=search&query=" + "a" * 81
        )

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_oversized_request(self):
        response = self.request(
            "mode=search&query=" + "a" * 2049
        )

        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()

    def test_provider_failure(self):
        self.provider.side_effect = KlipyUnavailable(
            "Sensitive internal details"
        )

        response = self.request()

        self.assertEqual(response.status_code, 503)

        self.assertNotIn(
            b"Sensitive internal details",
            response.content,
        )

    def test_user_rate_limit(self):
        for _ in range(6):
            self.assertEqual(
                self.request().status_code,
                200,
            )

        self.assertEqual(
            self.request().status_code,
            429,
        )

        self.assertEqual(self.provider.call_count, 6)

    def test_global_rate_limit(self):
        for number in range(60):
            consume_request_budget(
                SimpleNamespace(
                    pk=number + 1,
                    is_authenticated=True,
                    is_active=True,
                )
            )

        with self.assertRaises(GifRateLimitExceeded):
            consume_request_budget(
                SimpleNamespace(
                    pk=999,
                    is_authenticated=True,
                    is_active=True,
                )
            )

    def test_database_failure(self):
        with patch(
            "community.gif_rate_limits.get_locked_counter",
            side_effect=DatabaseError("Internal error"),
        ):
            response = self.request()

        self.assertEqual(response.status_code, 503)
        self.provider.assert_not_called()

    def test_csrf_required(self):
        request = self.factory.post(
            self.url,
            data="mode=trending",
            content_type="application/x-www-form-urlencoded",
        )

        request.user = self.user

        response = gif_search(request)

        self.assertEqual(response.status_code, 403)
        self.provider.assert_not_called()

    def test_get_rejected(self):
        request = self.factory.get(self.url)
        request.user = self.user

        response = gif_search(request)

        self.assertEqual(response.status_code, 405)
        self.provider.assert_not_called()

    def test_provider_failure_retains_request_charge(self):

        self.provider.side_effect = KlipyUnavailable(
            "Simulated provider failure"
        )

        response = self.request()

        self.assertEqual(response.status_code, 503)

        self.assertEqual(
            GifRateCounter.objects.get(
                pk=GLOBAL_KEY
            ).count,
            1,
        )

        self.assertEqual(
            GifRateCounter.objects.get(
                pk="klipy:user:1"
            ).count,
            1,
        )

        self.provider.assert_called_once()

    def test_invalid_request_consumes_no_budget(self):

        response = self.request(
            "mode=invalid"
        )

        self.assertEqual(response.status_code, 400)

        self.assertFalse(
            GifRateCounter.objects.exists()
        )

        self.provider.assert_not_called()
