
"""
DeCode private bug screenshot cloud-delivery tests.

Tests authorization, successful delivery, missing files,
and simulated Appwrite/storage failures.

All tests are offline. No real Appwrite API calls are made.
"""

import os
from contextlib import ExitStack
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.db import connections
from django.test import TestCase
from django.urls import reverse

from config.appwrite_client import AppwriteAPIError

from .models import BugReport


User = get_user_model()


class AppwriteScreenshotDownloadTests(TestCase):

    def setUp(self):
        self.cloud_toggle = patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        )
        self.cloud_toggle.start()
        self.addCleanup(self.cloud_toggle.stop)

        self.owner = User.objects.create_user(
            email="cloud-screenshot-owner@example.com",
            password="TestPassword123!",
        )

        self.outsider = User.objects.create_user(
            email="cloud-screenshot-outsider@example.com",
            password="TestPassword123!",
        )

        self.staff = User.objects.create_user(
            email="cloud-screenshot-staff@example.com",
            password="TestPassword123!",
        )
        self.staff.is_staff = True
        self.staff.save(update_fields=["is_staff"])

        self.admin = User.objects.create_user(
            email="cloud-screenshot-admin@example.com",
            password="TestPassword123!",
        )
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])

        permission = Permission.objects.get(
            codename="view_bugreport",
            content_type__app_label="support",
        )
        self.admin.user_permissions.add(permission)

        self.report = BugReport.objects.create(
            reporter=self.owner,
            title="Cloud screenshot delivery test",
            description=(
                "Verify private Appwrite screenshot "
                "delivery and error handling."
            ),
        )

        # Assign a storage name without uploading anything.
        self.report.screenshot.name = (
            f"bug_reports/{self.report.tracking_id}/"
            "test-image.png"
        )
        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            self.report.save(update_fields=["screenshot"])

        self.url = reverse(
            "support:bug_report_screenshot",
            kwargs={
                "tracking_id": self.report.tracking_id,
            },
        )

        self.storage = (
            BugReport._meta.get_field("screenshot").storage
        )

    def close_test_response(self, response):
        """
        Close streaming response resources without closing
        the active Django TestCase database transaction.

        HttpResponse.close() emits request_finished, which
        invokes close_old_connections.

        During TestCase atomic transactions, this can close
        the PostgreSQL connection and break subsequent tests.

        Temporarily protect initialized database connections
        while preserving normal response resource cleanup.

        This helper is test-only.
        """
        with ExitStack() as stack:
            for connection in connections.all(
                initialized_only=True
            ):
                stack.enter_context(
                    patch.object(
                        connection,
                        "close_if_unusable_or_obsolete",
                    )
                )

            response.close()

    def assert_private_headers(self, response):
        self.assertEqual(
            response["Cache-Control"],
            "private, no-store",
        )
        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

    def test_cloud_backend_is_selected(self):
        self.assertTrue(
            self.storage.use_cloud_storage
        )

    def test_owner_can_download_cloud_screenshot(self):
        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            return_value=ContentFile(
                b"\x89PNG\r\n\x1a\ncloud-test"
            ),
        ) as mocked_open:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "image/png",
        )
        self.assertIn(
            "attachment",
            response["Content-Disposition"],
        )
        self.assert_private_headers(response)

        self.assertEqual(
            b"".join(response.streaming_content),
            b"\x89PNG\r\n\x1a\ncloud-test",
        )

        self.close_test_response(response)

        mocked_open.assert_called_once_with(
            self.report.screenshot.name,
            mode="rb",
        )

    def test_authorized_admin_can_download(self):
        self.client.force_login(self.admin)

        with patch.object(
            self.storage,
            "open",
            return_value=ContentFile(b"cloud-image"),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        self.close_test_response(response)

    def test_outsider_is_denied_before_storage_access(self):
        self.client.force_login(self.outsider)

        with patch.object(
            self.storage,
            "open",
        ) as mocked_open:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_open.assert_not_called()

    def test_staff_without_permission_is_denied(self):
        self.client.force_login(self.staff)

        with patch.object(
            self.storage,
            "open",
        ) as mocked_open:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_open.assert_not_called()

    def test_anonymous_user_cannot_access_storage(self):
        with patch.object(
            self.storage,
            "open",
        ) as mocked_open:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        mocked_open.assert_not_called()

    def test_missing_cloud_file_returns_404(self):
        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=FileNotFoundError(
                "Cloud screenshot missing"
            ),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

    def test_appwrite_404_maps_to_missing_file(self):
        """
        Exercise the real Appwrite HTTP error translation,
        storage exception handling and Django 404 response
        without contacting any external service.
        """
        import requests

        self.client.force_login(self.owner)

        synthetic_config = {
            "APPWRITE_ENDPOINT":
                "https://appwrite.example.invalid/v1",
            "APPWRITE_PROJECT_ID": "decode-test-project",
            "APPWRITE_API_KEY": "synthetic-test-key",
            "APPWRITE_PRIVATE_BUCKET_ID": "decode-test-bucket",
        }

        expected_file_id = (
            self.storage.cloud_storage._file_id(
                self.report.screenshot.name
            )
        )

        expected_url = (
            synthetic_config["APPWRITE_ENDPOINT"]
            + "/storage/buckets/"
            + synthetic_config["APPWRITE_PRIVATE_BUCKET_ID"]
            + "/files/"
            + expected_file_id
            + "/download"
        )

        upstream_response = requests.Response()
        upstream_response.status_code = 404
        upstream_response.reason = "Not Found"
        upstream_response.url = expected_url
        upstream_response._content = b'{"message":"Not found"}'
        upstream_response._content_consumed = True

        with patch.dict(
            os.environ,
            synthetic_config,
        ), patch(
            "config.appwrite_client.requests.request",
            return_value=upstream_response,
        ) as mocked_request:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

        mocked_request.assert_called_once()

        request_kwargs = mocked_request.call_args.kwargs

        self.assertEqual(
            request_kwargs["method"],
            "GET",
        )

        self.assertEqual(
            request_kwargs["url"],
            expected_url,
        )

        self.assertFalse(
            request_kwargs["allow_redirects"]
        )

    def test_appwrite_401_returns_503(self):
        self.assert_appwrite_failure_returns_503(401)

    def test_appwrite_500_returns_503(self):
        self.assert_appwrite_failure_returns_503(500)

    def test_appwrite_503_returns_503(self):
        self.assert_appwrite_failure_returns_503(503)

    def assert_appwrite_failure_returns_503(
        self,
        status_code,
    ):
        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Simulated Appwrite failure",
                status_code=status_code,
            ),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response["Retry-After"],
            "60",
        )
        self.assert_private_headers(response)

    def test_os_error_returns_503(self):
        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=OSError(
                "Simulated storage failure"
            ),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 503)
        self.assert_private_headers(response)

    def test_unauthorized_user_during_outage_gets_404(self):
        self.client.force_login(self.outsider)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Storage unavailable",
                status_code=503,
            ),
        ) as mocked_open:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        mocked_open.assert_not_called()

    def test_post_method_is_not_allowed(self):
        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
        ) as mocked_open:
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, 405)
        mocked_open.assert_not_called()
