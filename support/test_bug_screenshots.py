
"""
DeCode private bug screenshot security tests.

Verifies:
- Owner and authorized admin access
- Unauthorized access restrictions
- Private screenshot storage
- Secure file delivery
- Cache prevention
- Missing file handling
- HTTP method restrictions

All screenshots are stored in a temporary test directory.
"""

from contextlib import ExitStack
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.test import TestCase
from django.urls import reverse

from PIL import Image

from .models import BugReport
from .storage import PrivateBugScreenshotStorage

from security.tests.approved_uploads import approved_fixture_file


User = get_user_model()


class BugScreenshotSecurityTests(TestCase):

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        # Keep test screenshots out of real private storage.
        self.storage = PrivateBugScreenshotStorage()
        self.storage.location = self.temp_directory.name

        self.storage_patch = patch.object(
            BugReport._meta.get_field("screenshot"),
            "storage",
            self.storage,
        )
        self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)

        self.owner = User.objects.create_user(
            email="screenshot-owner@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="screenshot-other@example.com",
            password="TestPassword123!",
        )

        self.staff_user = User.objects.create_user(
            email="screenshot-staff@example.com",
            password="TestPassword123!",
        )
        self.staff_user.is_staff = True
        self.staff_user.save(update_fields=["is_staff"])

        self.admin_user = User.objects.create_user(
            email="screenshot-admin@example.com",
            password="TestPassword123!",
        )
        self.admin_user.is_staff = True
        self.admin_user.save(update_fields=["is_staff"])

        permission = Permission.objects.get(
            codename="view_bugreport",
            content_type__app_label="support",
        )
        self.admin_user.user_permissions.add(permission)

    def close_test_response(self, response):
        """
        Close streaming response resources without closing
        the active Django TestCase database transaction.

        HttpResponse.close() emits request_finished, which
        invokes Django's close_old_connections receiver.

        During an active TestCase atomic transaction,
        this may close the PostgreSQL connection.

        Temporarily protect initialized database connections
        during response cleanup.

        This helper does not disconnect global signals.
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

    def make_screenshot(self):
        buffer = BytesIO()

        image = Image.new(
            "RGB",
            (32, 32),
            color="white",
        )

        image.save(
            buffer,
            format="PNG",
        )

        return SimpleUploadedFile(
            "screenshot.png",
            buffer.getvalue(),
            content_type="image/png",
        )

    def create_report(self, with_screenshot=True):
        report = BugReport(
            reporter=self.owner,
            title="Screenshot access test",
            description=(
                "Testing private screenshot authorization "
                "and protected file delivery."
            ),
        )

        if with_screenshot:
            report.screenshot = approved_fixture_file(self.make_screenshot())

        report.save()

        return report

    def screenshot_url(self, report):
        return reverse(
            "support:bug_report_screenshot",
            kwargs={
                "tracking_id": report.tracking_id,
            },
        )

    def test_owner_can_download_screenshot(self):
        report = self.create_report()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response["Content-Type"],
            "image/png",
        )

        self.assertIn(
            "attachment",
            response["Content-Disposition"],
        )

        self.assertTrue(response.streaming)

        content = b"".join(
            response.streaming_content
        )

        self.assertTrue(
            content.startswith(b"\x89PNG\r\n\x1a\n")
        )

        self.close_test_response(response)

    def test_other_user_cannot_download_screenshot(self):
        report = self.create_report()

        self.client.force_login(self.other_user)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 404)

    def test_anonymous_user_cannot_download_screenshot(self):
        report = self.create_report()

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "next=",
            response["Location"],
        )

    def test_staff_without_permission_cannot_download(self):
        report = self.create_report()

        self.client.force_login(self.staff_user)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 404)

    def test_authorized_admin_can_download(self):
        report = self.create_report()

        self.client.force_login(self.admin_user)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 200)

        self.close_test_response(response)

    def test_non_staff_with_permission_cannot_download(self):
        report = self.create_report()

        permission = Permission.objects.get(
            codename="view_bugreport",
            content_type__app_label="support",
        )

        self.other_user.user_permissions.add(
            permission
        )

        self.client.force_login(self.other_user)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 404)

    def test_report_without_screenshot_returns_404(self):
        report = self.create_report(
            with_screenshot=False
        )

        self.client.force_login(self.owner)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 404)

    def test_unknown_tracking_id_returns_404(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "support:bug_report_screenshot",
                kwargs={
                    "tracking_id": "BUG-NOTFOUND",
                },
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_private_storage_has_no_public_url(self):
        report = self.create_report()

        with self.assertRaises(ValueError):
            report.screenshot.url

    def test_screenshot_response_disables_caching(self):
        report = self.create_report()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response["Cache-Control"],
            "private, no-store",
        )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

        self.close_test_response(response)

    def test_post_method_not_allowed(self):
        report = self.create_report()

        self.client.force_login(self.owner)

        response = self.client.post(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 405)

    def test_missing_physical_file_returns_404(self):
        report = self.create_report()

        report.screenshot.storage.delete(
            report.screenshot.name
        )

        self.client.force_login(self.owner)

        response = self.client.get(
            self.screenshot_url(report)
        )

        self.assertEqual(response.status_code, 404)
