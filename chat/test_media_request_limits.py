
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.conf import settings
from django.http import HttpResponse
from django.test import SimpleTestCase
from django.urls import get_resolver

from security.media_request_limits import (
    CHAT_REQUEST_LIMIT,
    COMMUNITY_REQUEST_LIMIT,
    MediaRequestLimitsMiddleware,
)


class MediaRequestLimitTests(SimpleTestCase):

    def setUp(self):

        self.downstream = Mock(
            return_value=HttpResponse("OK")
        )

        self.middleware = MediaRequestLimitsMiddleware(
            self.downstream
        )

    def request(self, length, method="POST"):

        return SimpleNamespace(
            method=method,
            content_type="multipart/form-data",
            path_info="/qa/upload/",
            META={"CONTENT_LENGTH": length},
        )

    def route(self, app, name):

        return SimpleNamespace(
            app_names=[app],
            func=SimpleNamespace(__name__=name),
        )

    def invoke(self, request, app="chat",
               name="upload_attachment"):

        with patch(
            "security.media_request_limits.resolve",
            return_value=self.route(app, name),
        ):
            return self.middleware(request)

    def test_chat_request_boundary(self):

        response = self.invoke(
            self.request(str(CHAT_REQUEST_LIMIT))
        )

        self.assertEqual(response.status_code, 200)
        self.downstream.assert_called_once()

    def test_oversized_chat_request(self):

        response = self.invoke(
            self.request(str(CHAT_REQUEST_LIMIT + 1))
        )

        self.assertEqual(response.status_code, 413)
        self.downstream.assert_not_called()

    def test_community_request_boundary(self):

        response = self.invoke(
            self.request(str(COMMUNITY_REQUEST_LIMIT)),
            "community",
            "create_post",
        )

        self.assertEqual(response.status_code, 200)

    def test_oversized_community_creation(self):

        response = self.invoke(
            self.request(str(COMMUNITY_REQUEST_LIMIT + 1)),
            "community",
            "create_post",
        )

        self.assertEqual(response.status_code, 413)
        self.downstream.assert_not_called()

    def test_oversized_community_edit(self):

        response = self.invoke(
            self.request(str(COMMUNITY_REQUEST_LIMIT + 1)),
            "community",
            "edit_post",
        )

        self.assertEqual(response.status_code, 413)
        self.downstream.assert_not_called()

    def test_missing_length(self):

        response = self.invoke(self.request(None))

        self.assertEqual(response.status_code, 411)
        self.downstream.assert_not_called()

    def test_invalid_lengths(self):

        for value in (
            "-1", "invalid", "1.5",
            "9" * 100, "???",
        ):
            with self.subTest(value=value):

                response = self.invoke(
                    self.request(value)
                )

                self.assertEqual(
                    response.status_code, 400
                )

        self.downstream.assert_not_called()

    def test_unrelated_upload_unchanged(self):

        response = self.invoke(
            self.request("999999999"),
            "workspace",
            "upload_resource",
        )

        self.assertEqual(response.status_code, 200)

    def test_get_request_unchanged(self):

        response = self.invoke(
            self.request(None, method="GET")
        )

        self.assertEqual(response.status_code, 200)

    def test_non_multipart_request_unchanged(self):

        request = self.request(None)
        request.content_type = "application/json"

        response = self.invoke(request)

        self.assertEqual(response.status_code, 200)

    def test_error_response_is_not_cacheable(self):

        response = self.invoke(
            self.request(str(CHAT_REQUEST_LIMIT + 1))
        )

        self.assertEqual(
            response["Cache-Control"],
            "private, no-store",
        )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

    def test_middleware_precedes_csrf(self):

        middleware = settings.MIDDLEWARE

        self.assertLess(
            middleware.index(
                "security.media_request_limits."
                "MediaRequestLimitsMiddleware"
            ),
            middleware.index(
                "django.middleware.csrf.CsrfViewMiddleware"
            ),
        )

    def test_real_url_configuration(self):

        from django.urls import URLResolver, resolve, reverse
        from security.media_request_limits import (
            get_request_limit,
        )

        discovered = set()

        def walk(patterns, namespaces=()):

            for pattern in patterns:

                if isinstance(pattern, URLResolver):

                    next_namespaces = namespaces

                    if pattern.namespace:
                        next_namespaces += (
                            pattern.namespace,
                        )

                    walk(
                        pattern.url_patterns,
                        next_namespaces,
                    )

                    continue

                name = pattern.callback.__name__

                if name not in {
                    "upload_attachment",
                    "create_post",
                    "edit_post",
                }:
                    continue

                if not pattern.name:
                    continue

                if not set(namespaces) & {
                    "chat", "community",
                }:
                    continue

                kwargs = {
                    key: 1
                    for key in pattern.pattern.converters
                }

                url = reverse(
                    ":".join(
                        namespaces + (pattern.name,)
                    ),
                    kwargs=kwargs,
                )

                request = self.request("1")
                request.path_info = url

                match = resolve(url)

                expected = (
                    CHAT_REQUEST_LIMIT
                    if name == "upload_attachment"
                    else COMMUNITY_REQUEST_LIMIT
                )

                self.assertEqual(
                    get_request_limit(request),
                    expected,
                )

                discovered.add(name)

        walk(get_resolver().url_patterns)

        self.assertEqual(
            discovered,
            {
                "upload_attachment",
                "create_post",
                "edit_post",
            },
        )
