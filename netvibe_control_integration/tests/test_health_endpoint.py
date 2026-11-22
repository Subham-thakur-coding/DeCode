"""Security tests for the manual production health endpoint."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from netvibe_control_integration.checks import ApplicationHealth
from netvibe_control_integration.health import HealthReportResult


User = get_user_model()

TEST_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "decode-health-endpoint-tests",
    }
}

TEST_ENV = {
    "NETVIBE_CONTROL_ENABLED": "true",
}


@override_settings(CACHES=TEST_CACHES)
class ManualHealthEndpointTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            email="health-admin@example.com",
            password="TestPassword123!",
        )
        cls.developer = User.objects.create_user(
            email="health-developer@example.com",
            password="TestPassword123!",
        )
        cls.staff = User.objects.create_user(
            email="health-staff@example.com",
            password="TestPassword123!",
            is_staff=True,
        )
        cls.inactive_superuser = User.objects.create_superuser(
            email="health-inactive@example.com",
            password="TestPassword123!",
        )
        cls.inactive_superuser.is_active = False
        cls.inactive_superuser.save(update_fields=["is_active"])

    def setUp(self):
        cache.clear()
        self.url = reverse("netvibe_control_manual_health_report")
        self.client = Client(enforce_csrf_checks=True)

    def test_anonymous_request_denied(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)

    def test_developer_denied(self):
        self.client.force_login(self.developer)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)

    def test_staff_without_superuser_denied(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)

    def test_inactive_superuser_denied(self):
        self.client.force_login(self.inactive_superuser)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)

    def test_get_method_denied(self):
        self.client.force_login(self.superuser)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)

    def test_csrf_required(self):
        self.client.force_login(self.superuser)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)

    def test_disabled_integration_denied(self):
        self.client.force_login(self.superuser)
        with patch(
            "netvibe_control_integration.views.is_control_enabled",
            return_value=False,
        ):
            response = self.client.post(
                self.url,
                HTTP_X_CSRFTOKEN="invalid",
            )
        # CSRF must reject before integration execution.
        self.assertEqual(response.status_code, 403)

    def test_successful_reporting_and_cooldown(self):
        self.client = Client()
        self.client.force_login(self.superuser)

        with (
            patch(
                "netvibe_control_integration.views.is_control_enabled",
                return_value=True,
            ),
            patch(
                "netvibe_control_integration.views.evaluate_application_health",
                return_value=ApplicationHealth(
                    status="HEALTHY",
                    message="Operational.",
                ),
            ) as evaluate,
            patch(
                "netvibe_control_integration.views.report_health",
                return_value=HealthReportResult(
                    sent=True,
                    success=True,
                    status_code=201,
                ),
            ) as report,
        ):
            first = self.client.post(self.url)
            second = self.client.post(self.url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["status"], "HEALTHY")
        self.assertEqual(second.status_code, 429)
        evaluate.assert_called_once()
        report.assert_called_once_with(
            status="HEALTHY",
            message="Operational.",
        )

    def test_delivery_failure_is_sanitized(self):
        self.client = Client()
        self.client.force_login(self.superuser)

        with (
            patch(
                "netvibe_control_integration.views.is_control_enabled",
                return_value=True,
            ),
            patch(
                "netvibe_control_integration.views.evaluate_application_health",
                return_value=ApplicationHealth(
                    status="DOWN",
                    message="Database connectivity check failed.",
                ),
            ),
            patch(
                "netvibe_control_integration.views.report_health",
                return_value=HealthReportResult(
                    sent=True,
                    success=False,
                    status_code=401,
                    error="Sensitive upstream details",
                ),
            ),
        ):
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, 502)
        self.assertNotIn(
            "Sensitive upstream details",
            response.content.decode(),
        )

    def test_cache_failure_blocks_reporting(self):
        self.client = Client()
        self.client.force_login(self.superuser)

        with (
            patch(
                "netvibe_control_integration.views.is_control_enabled",
                return_value=True,
            ),
            patch(
                "netvibe_control_integration.views.cache.add",
                side_effect=RuntimeError("Redis unavailable"),
            ),
            patch(
                "netvibe_control_integration.views.report_health",
            ) as report,
        ):
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, 503)
        report.assert_not_called()
