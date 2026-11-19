
import uuid

from django.conf import settings
from django.test import (
    RequestFactory,
    SimpleTestCase,
    override_settings,
)
from django.urls import reverse

from .views import _absolute_url


class NewsletterProductionSecurityTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=True,
    )
    def test_http_requests_redirect_to_https(self):
        response = self.client.get(
            reverse("newsletter:resend")
        )

        self.assertEqual(
            response.status_code,
            301,
        )

        self.assertTrue(
            response["Location"].startswith(
                "https://"
            )
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
        SESSION_COOKIE_SECURE=True,
        CSRF_COOKIE_SECURE=True,
    )
    def test_secure_cookie_settings(self):
        self.assertTrue(
            settings.SESSION_COOKIE_SECURE
        )

        self.assertTrue(
            settings.CSRF_COOKIE_SECURE
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
    )
    def test_production_email_link_rejects_http(self):
        request = self.factory.get(
            "/newsletter/resend/",
            secure=False,
        )

        with self.assertRaises(ValueError):
            _absolute_url(
                request,
                "newsletter:verify",
                uuid.uuid4(),
            )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
    )
    def test_production_email_link_accepts_https(self):
        request = self.factory.get(
            "/newsletter/resend/",
            secure=True,
        )

        url = _absolute_url(
            request,
            "newsletter:verify",
            uuid.uuid4(),
        )

        self.assertTrue(
            url.startswith("https://")
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
        SECURE_PROXY_SSL_HEADER=(
            "HTTP_X_FORWARDED_PROTO",
            "https",
        ),
    )
    def test_trusted_proxy_https_header(self):
        request = self.factory.get(
            "/newsletter/resend/",
            HTTP_X_FORWARDED_PROTO="https",
        )

        self.assertTrue(
            request.is_secure()
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
        SECURE_PROXY_SSL_HEADER=None,
    )
    def test_untrusted_proxy_header_is_ignored(self):
        request = self.factory.get(
            "/newsletter/resend/",
            HTTP_X_FORWARDED_PROTO="https",
        )

        self.assertFalse(
            request.is_secure()
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
    )
    def test_verification_page_disables_caching(self):
        url = reverse(
            "newsletter:verify",
            kwargs={"token": uuid.uuid4()},
        )

        response = self.client.get(
            url,
            secure=True,
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
    )
    def test_unsubscribe_page_disables_caching(self):
        url = reverse(
            "newsletter:unsubscribe",
            kwargs={"token": uuid.uuid4()},
        )

        response = self.client.get(
            url,
            secure=True,
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["testserver"],
        SECURE_SSL_REDIRECT=False,
    )
    def test_resend_page_disables_caching(self):
        response = self.client.get(
            reverse("newsletter:resend"),
            secure=True,
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )
