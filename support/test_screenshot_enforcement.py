"""HTTP and private storage tests for screenshot malware enforcement."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from security.enforcement import UploadRejectedError
from security.results import ScanResult, ScanStatus

from support.models import BugReport
from support.storage import PrivateBugScreenshotStorage
from support.test_screenshot_security import (
    make_screenshot,
    make_verified,
)
from support.views import (
    BUG_REPORT_RATE_LIMIT,
    BUG_REPORT_RATE_WINDOW,
)


class ScreenshotEnforcementTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email="screenshot-enforcement@example.com",
            password="ControlledTestPassword123!",
        )

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.storage = PrivateBugScreenshotStorage(
            location=self.directory.name,
        )

        storage_patch = patch.object(
            BugReport._meta.get_field("screenshot"),
            "storage",
            self.storage,
        )

        storage_patch.start()
        self.addCleanup(storage_patch.stop)

        save_patch = patch.object(
            self.storage,
            "_save",
            wraps=self.storage._save,
        )

        self.storage_save = save_patch.start()
        self.addCleanup(save_patch.stop)

        scanner_patch = patch(
            "support.views.inspect_screenshot_upload",
            side_effect=make_verified,
        )

        self.inspect = scanner_patch.start()
        self.addCleanup(scanner_patch.stop)

        self.counter_key = (
            f"support:bug:user:{self.user.pk}:count"
        )

        cache.delete(self.counter_key)
        self.addCleanup(cache.delete, self.counter_key)

        self.client.force_login(self.user)

        self.url = reverse(
            "support:submit_bug_report"
        )

    def data(self, **overrides):
        data = {
            "title": "Screenshot enforcement test",
            "description": (
                "Verify centralized screenshot malware "
                "inspection before private storage."
            ),
            "steps_to_reproduce": "",
            "expected_behavior": "",
            "actual_behavior": "",
            "severity": BugReport.Severity.MEDIUM,
        }

        data.update(overrides)
        return data

    def upload(self, image_format="PNG", **overrides):
        with make_screenshot(image_format) as screenshot:
            return self.client.post(
                self.url,
                self.data(
                    screenshot=screenshot,
                    **overrides,
                ),
            )

    def stored_files(self):
        return [
            path
            for path in Path(self.directory.name).rglob("*")
            if path.is_file()
        ]

    def reject(self, status, reason, signature=""):
        self.inspect.side_effect = UploadRejectedError(
            ScanResult(
                status=status,
                backend="controlled-screenshot-test",
                reason_code=reason,
                signature=signature,
                sha256="96fa31480e1415b772f1bf34de6399836f5a965bc2635496c0d900898a9cf22f" if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else "",
                size_bytes=36 if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else 0,
            )
        )

    def assert_blocked(self, response, status=200):
        self.assertEqual(response.status_code, status)
        self.assertFalse(BugReport.objects.exists())
        self.storage_save.assert_not_called()
        self.assertEqual(self.stored_files(), [])

    def test_clean_png_is_stored(self):
        response = self.upload()

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()
        self.storage_save.assert_called_once()

        report = BugReport.objects.get()

        self.assertEqual(report.reporter, self.user)
        self.assertEqual(report.status, BugReport.Status.NEW)
        self.assertTrue(
            self.storage.exists(report.screenshot.name)
        )

    def test_clean_jpeg_is_stored(self):
        response = self.upload("JPEG")

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()

        report = BugReport.objects.get()

        self.assertTrue(
            report.screenshot.name.endswith(".jpg")
        )

    def test_clean_webp_is_stored(self):
        response = self.upload("WEBP")

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()

        report = BugReport.objects.get()

        self.assertTrue(
            report.screenshot.name.endswith(".webp")
        )

    def test_storage_receives_exact_verified_bytes(self):
        with make_screenshot() as screenshot:
            expected = screenshot.read()
            screenshot.seek(0)

            response = self.client.post(
                self.url,
                self.data(screenshot=screenshot),
            )

        self.assertEqual(response.status_code, 302)

        report = BugReport.objects.get()

        with self.storage.open(
            report.screenshot.name,
            "rb",
        ) as stored:
            actual = stored.read()

        self.assertEqual(actual, expected)

        self.assertEqual(
            hashlib.sha256(actual).hexdigest(),
            hashlib.sha256(expected).hexdigest(),
        )

    def test_scan_occurs_before_storage(self):
        def inspect_before_storage(upload):
            self.storage_save.assert_not_called()
            self.assertFalse(BugReport.objects.exists())

            return make_verified(upload)

        self.inspect.side_effect = inspect_before_storage

        response = self.upload()

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()
        self.storage_save.assert_called_once()

    def test_original_mutation_does_not_change_storage(self):
        captured = {}

        def inspect_and_modify(upload):
            verified = make_verified(upload)
            captured["content"] = verified.content

            upload.seek(0)
            upload.write(b"changed-original")
            upload.seek(0)

            return verified

        self.inspect.side_effect = inspect_and_modify

        response = self.upload()

        self.assertEqual(response.status_code, 302)

        report = BugReport.objects.get()

        with self.storage.open(
            report.screenshot.name,
            "rb",
        ) as stored:
            self.assertEqual(
                stored.read(),
                captured["content"],
            )

    def test_infected_screenshot_blocked(self):
        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test.Signature",
        )

        response = self.upload()

        self.assert_blocked(response)
        self.inspect.assert_called_once()

        result = (
            response.context["form"]
            .screenshot_security_result
        )

        self.assertTrue(result.requires_incident)

        self.assertIn(
            "screenshot",
            response.context["form"].errors,
        )

    def test_suspicious_screenshot_blocked(self):
        self.reject(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            "Controlled.Suspicious",
        )

        response = self.upload()

        self.assert_blocked(response)

        self.assertTrue(
            response.context["form"]
            .screenshot_security_result.requires_incident
        )

    def test_scanner_unavailable_blocks_upload(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        response = self.upload()

        self.assert_blocked(response)

        self.assertFalse(
            response.context["form"]
            .screenshot_security_result.requires_incident
        )

    def test_scanner_timeout_blocks_upload(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
        )

        self.assert_blocked(self.upload())

    def test_configuration_error_blocks_upload(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.assert_blocked(self.upload())

    def test_protocol_error_blocks_upload(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_PROTOCOL_ERROR",
        )

        self.assert_blocked(self.upload())

    def test_report_without_screenshot_works_during_outage(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        response = self.client.post(
            self.url,
            self.data(),
        )

        self.assertEqual(response.status_code, 302)

        self.inspect.assert_not_called()
        self.storage_save.assert_not_called()

        report = BugReport.objects.get()

        self.assertFalse(report.screenshot)
        self.assertEqual(report.reporter, self.user)

    def test_anonymous_upload_never_reaches_scanner(self):
        self.client.logout()

        response = self.upload()

        self.assert_blocked(response, status=302)
        self.inspect.assert_not_called()

    def test_rate_limited_upload_never_reaches_scanner(self):
        cache.set(
            self.counter_key,
            BUG_REPORT_RATE_LIMIT,
            BUG_REPORT_RATE_WINDOW,
        )

        response = self.upload()

        self.assert_blocked(response, status=429)
        self.inspect.assert_not_called()

    def test_rejected_threat_consumes_rate_limit(self):
        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test.Signature",
        )

        self.assert_blocked(self.upload())

        self.assertEqual(
            cache.get(self.counter_key),
            1,
        )

    def test_invalid_image_never_reaches_scanner(self):
        with SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        ) as screenshot:
            response = self.client.post(
                self.url,
                self.data(screenshot=screenshot),
            )

        self.assert_blocked(response)
        self.inspect.assert_not_called()

    def test_invalid_report_never_reaches_scanner(self):
        response = self.upload(title="")

        self.assert_blocked(response)
        self.inspect.assert_not_called()

    def test_mime_mismatch_never_reaches_scanner(self):
        with make_screenshot() as screenshot:
            screenshot.content_type = "image/jpeg"

            response = self.client.post(
                self.url,
                self.data(screenshot=screenshot),
            )

        self.assert_blocked(response)
        self.inspect.assert_not_called()

    def test_signature_not_exposed_to_user(self):
        signature = "Controlled.Internal.Signature"

        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            signature,
        )

        response = self.upload()

        self.assert_blocked(response)

        self.assertNotContains(
            response,
            signature,
        )

    def test_get_does_not_require_scanner(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.inspect.assert_not_called()
        self.storage_save.assert_not_called()

    def test_storage_remains_private(self):
        response = self.upload()

        self.assertEqual(response.status_code, 302)

        report = BugReport.objects.get()

        with self.assertRaises(ValueError):
            self.storage.url(report.screenshot.name)

        self.assertTrue(
            report.screenshot.name.startswith(
                f"bug_reports/{report.tracking_id}/"
            )
        )
