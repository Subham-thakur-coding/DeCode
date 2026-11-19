
"""
Regression tests for DeCode's production error pages.

These tests verify that Django renders branded error responses
without exposing internal exception details.

No database access is required.
"""

from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import HttpRequest
from django.test import Client, SimpleTestCase, override_settings
from django.urls import clear_url_caches, path
from django.views.defaults import (
    bad_request,
    permission_denied,
    server_error,
)


def simulated_server_failure(request):
    raise RuntimeError("DECODE_PRIVATE_EXCEPTION_DETAILS")


error_test_urlpatterns = [
    path(
        "test-unexpected-failure/",
        simulated_server_failure,
    ),
]


class ErrorPageTests(SimpleTestCase):
    """Verify DeCode's production error-page templates."""

    def make_request(self, path_value="/test-error/"):
        request = HttpRequest()
        request.method = "GET"
        request.path = path_value
        return request

    @override_settings(DEBUG=False)
    def test_400_status_code(self):
        response = bad_request(
            self.make_request(),
            SuspiciousOperation("PRIVATE_BAD_REQUEST_DETAILS"),
        )

        self.assertEqual(response.status_code, 400)

    @override_settings(DEBUG=False)
    def test_400_displays_branding_and_message(self):
        response = bad_request(
            self.make_request(),
            SuspiciousOperation("PRIVATE_BAD_REQUEST_DETAILS"),
        )

        self.assertContains(
            response,
            "DeCode",
            status_code=400,
        )
        self.assertContains(
            response,
            "We couldn't process your request.",
            status_code=400,
        )

    @override_settings(DEBUG=False)
    def test_400_hides_exception_details(self):
        response = bad_request(
            self.make_request(),
            SuspiciousOperation("PRIVATE_BAD_REQUEST_DETAILS"),
        )

        self.assertNotContains(
            response,
            "PRIVATE_BAD_REQUEST_DETAILS",
            status_code=400,
        )

    @override_settings(DEBUG=False)
    def test_403_status_code(self):
        response = permission_denied(
            self.make_request(),
            PermissionDenied("PRIVATE_PERMISSION_DETAILS"),
        )

        self.assertEqual(response.status_code, 403)

    @override_settings(DEBUG=False)
    def test_403_displays_branding_and_message(self):
        response = permission_denied(
            self.make_request(),
            PermissionDenied("PRIVATE_PERMISSION_DETAILS"),
        )

        self.assertContains(
            response,
            "DeCode",
            status_code=403,
        )
        self.assertContains(
            response,
            "Access denied.",
            status_code=403,
        )

    @override_settings(DEBUG=False)
    def test_403_hides_exception_details(self):
        response = permission_denied(
            self.make_request(),
            PermissionDenied("PRIVATE_PERMISSION_DETAILS"),
        )

        self.assertNotContains(
            response,
            "PRIVATE_PERMISSION_DETAILS",
            status_code=403,
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
    )
    def test_404_status_code(self):
        response = self.client.get(
            "/decode-page-that-does-not-exist/"
        )

        self.assertEqual(response.status_code, 404)

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
    )
    def test_404_displays_branding_and_message(self):
        response = self.client.get(
            "/decode-page-that-does-not-exist/"
        )

        self.assertContains(
            response,
            "DeCode",
            status_code=404,
        )
        self.assertContains(
            response,
            "This page couldn't be found.",
            status_code=404,
        )

    @override_settings(DEBUG=False)
    def test_500_status_code(self):
        response = server_error(self.make_request())

        self.assertEqual(response.status_code, 500)

    @override_settings(DEBUG=False)
    def test_500_displays_branding_and_message(self):
        response = server_error(self.make_request())

        self.assertContains(
            response,
            "DeCode",
            status_code=500,
        )
        self.assertContains(
            response,
            "Something went wrong.",
            status_code=500,
        )

    @override_settings(DEBUG=False)
    def test_500_hides_technical_traceback(self):
        response = server_error(self.make_request())

        self.assertNotContains(
            response,
            "Traceback (most recent call last)",
            status_code=500,
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
    )
    def test_500_real_exception_returns_branded_page(self):
        """
        Simulate a real request exception without modifying
        the application's production URL configuration.
        """

        with override_settings(
            ROOT_URLCONF=__name__,
        ):
            urlpatterns = error_test_urlpatterns

            # Django resolves URL patterns from this module.
            # The module-level urlpatterns are defined below.
            clear_url_caches()

            client = Client(
                raise_request_exception=False,
            )

            response = client.get(
                "/test-unexpected-failure/"
            )

            self.assertEqual(response.status_code, 500)
            self.assertContains(
                response,
                "Something went wrong.",
                status_code=500,
            )
            self.assertNotContains(
                response,
                "DECODE_PRIVATE_EXCEPTION_DETAILS",
                status_code=500,
            )


# Isolated URL configuration for the simulated 500 test.
urlpatterns = error_test_urlpatterns
