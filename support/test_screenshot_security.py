"""Offline tests for centralized screenshot malware inspection."""

import hashlib
from io import BytesIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image

from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
)
from security.results import ScanResult, ScanStatus

from support.screenshot_security import (
    MAX_SCREENSHOT_BYTES,
    inspect_screenshot_upload,
)


def make_screenshot(image_format="PNG"):
    buffer = BytesIO()

    Image.new(
        "RGB",
        (64, 64),
        color="blue",
    ).save(buffer, format=image_format)

    extensions = {
        "PNG": "png",
        "JPEG": "jpg",
        "WEBP": "webp",
    }

    mime_types = {
        "PNG": "image/png",
        "JPEG": "image/jpeg",
        "WEBP": "image/webp",
    }

    return SimpleUploadedFile(
        f"screenshot.{extensions[image_format]}",
        buffer.getvalue(),
        content_type=mime_types[image_format],
    )


def make_verified(upload):
    from security.tests.approved_uploads import (
        make_approved_upload,
    )

    return make_approved_upload(upload)


class ScreenshotSecurityTests(SimpleTestCase):

    def setUp(self):
        self.upload = make_screenshot()
        self.addCleanup(self.upload.close)

        patcher = patch(
            "support.screenshot_security.enforce_upload"
        )

        self.enforce = patcher.start()
        self.addCleanup(patcher.stop)

        self.enforce.side_effect = make_verified

    def assert_rejected(self, upload, reason):
        with self.assertRaises(UploadRejectedError) as error:
            inspect_screenshot_upload(upload)

        self.assertEqual(
            error.exception.result.reason_code,
            reason,
        )

        return error.exception

    def test_clean_png_approved(self):
        verified = inspect_screenshot_upload(self.upload)

        self.assertTrue(verified.result.is_clean)
        self.enforce.assert_called_once_with(self.upload)

    def test_clean_jpeg_approved(self):
        with make_screenshot("JPEG") as upload:
            verified = inspect_screenshot_upload(upload)

            self.assertEqual(
                verified.content_type,
                "image/jpeg",
            )

    def test_clean_webp_approved(self):
        with make_screenshot("WEBP") as upload:
            verified = inspect_screenshot_upload(upload)

            self.assertEqual(
                verified.content_type,
                "image/webp",
            )

    def test_verified_content_matches_original(self):
        expected = self.upload.read()

        verified = inspect_screenshot_upload(self.upload)

        self.assertEqual(verified.content, expected)

    def test_verified_fingerprint_matches_content(self):
        verified = inspect_screenshot_upload(self.upload)

        self.assertEqual(
            verified.result.sha256,
            hashlib.sha256(verified.content).hexdigest(),
        )

    def test_original_position_preserved(self):
        self.upload.seek(7)

        inspect_screenshot_upload(self.upload)

        self.assertEqual(self.upload.tell(), 7)

    def test_original_stream_remains_open(self):
        inspect_screenshot_upload(self.upload)

        self.assertFalse(self.upload.closed)

    def test_filename_preserved(self):
        verified = inspect_screenshot_upload(self.upload)

        self.assertEqual(
            verified.name,
            "screenshot.png",
        )

    def test_content_type_preserved(self):
        verified = inspect_screenshot_upload(self.upload)

        self.assertEqual(
            verified.content_type,
            "image/png",
        )

    def test_verified_storage_stream(self):
        verified = inspect_screenshot_upload(self.upload)

        with verified.open_upload() as approved:
            self.assertEqual(
                approved.read(),
                verified.content,
            )

        self.assertTrue(approved.closed)

    def test_snapshot_independent_of_original(self):
        verified = inspect_screenshot_upload(self.upload)
        expected = verified.content

        self.upload.seek(0)
        self.upload.write(b"changed")

        with verified.open_upload() as approved:
            self.assertEqual(approved.read(), expected)

    def test_existing_filename_rejected(self):
        self.assert_rejected(
            "bug_reports/existing.png",
            "UPLOAD_INSPECTION_FAILED",
        )

        self.enforce.assert_not_called()

    def test_none_rejected(self):
        self.assert_rejected(
            None,
            "UPLOAD_INSPECTION_FAILED",
        )

        self.enforce.assert_not_called()

    def test_empty_upload_rejected(self):
        with SimpleUploadedFile(
            "empty.png",
            b"",
            content_type="image/png",
        ) as upload:
            self.assert_rejected(
                upload,
                "UPLOAD_INSPECTION_FAILED",
            )

        self.enforce.assert_not_called()

    def test_invalid_declared_size_rejected(self):
        self.upload.size = True

        self.assert_rejected(
            self.upload,
            "UPLOAD_INSPECTION_FAILED",
        )

        self.enforce.assert_not_called()

    def test_declared_oversized_upload_rejected(self):
        self.upload.size = MAX_SCREENSHOT_BYTES + 1

        self.assert_rejected(
            self.upload,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.enforce.assert_not_called()

    def test_actual_oversized_upload_rejected(self):
        with SimpleUploadedFile(
            "large.png",
            b"x" * (MAX_SCREENSHOT_BYTES + 1),
            content_type="image/png",
        ) as upload:
            upload.size = 1

            self.assert_rejected(
                upload,
                "UPLOAD_SIZE_LIMIT_EXCEEDED",
            )

        self.enforce.assert_not_called()

    def test_exact_size_limit_accepted(self):
        with SimpleUploadedFile(
            "boundary.png",
            b"x" * MAX_SCREENSHOT_BYTES,
            content_type="image/png",
        ) as upload:
            verified = inspect_screenshot_upload(upload)

            self.assertEqual(
                verified.size,
                MAX_SCREENSHOT_BYTES,
            )

    def test_size_mismatch_rejected(self):
        self.upload.size += 1

        self.assert_rejected(
            self.upload,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

        self.enforce.assert_not_called()

    def test_closed_upload_rejected(self):
        self.upload.close()

        self.assert_rejected(
            self.upload,
            "UPLOAD_INSPECTION_FAILED",
        )

        self.enforce.assert_not_called()

    def test_invalid_scanner_response_rejected(self):
        self.enforce.side_effect = None
        self.enforce.return_value = None

        self.assert_rejected(
            self.upload,
            "SCANNER_PROTOCOL_ERROR",
        )

    def test_verified_size_mismatch_rejected(self):
        self.enforce.side_effect = None

        with SimpleUploadedFile(
            "other.png",
            b"other content",
            content_type="image/png",
        ) as other:
            self.enforce.return_value = make_verified(other)

        self.assert_rejected(
            self.upload,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

    def test_verified_oversized_snapshot_rejected(self):
        self.enforce.side_effect = None

        with SimpleUploadedFile(
            "large.png",
            b"x" * (MAX_SCREENSHOT_BYTES + 1),
            content_type="image/png",
        ) as other:
            self.enforce.return_value = make_verified(other)

        self.assert_rejected(
            self.upload,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

    def assert_scanner_rejection(
        self,
        status,
        reason,
        requires_incident,
        signature="",
    ):
        result = ScanResult(
            status=status,
            backend="controlled-test",
            reason_code=reason,
            signature=signature,
        )

        self.enforce.side_effect = UploadRejectedError(
            result
        )

        error = self.assert_rejected(
            self.upload,
            reason,
        )

        self.assertEqual(
            error.result.status,
            status,
        )

        self.assertEqual(
            error.requires_incident,
            requires_incident,
        )

        self.assertIs(error.result, result)

    def test_infected_screenshot_rejected(self):
        self.assert_scanner_rejection(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            True,
            signature="Controlled.Test.Signature",
        )

    def test_suspicious_screenshot_rejected(self):
        self.assert_scanner_rejection(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            True,
            signature="Controlled.Suspicious",
        )

    def test_scanner_unavailable_without_incident(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
            False,
        )

    def test_scanner_timeout_without_incident(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
            False,
        )

    def test_configuration_error_without_incident(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_CONFIGURATION_ERROR",
            False,
        )

    def test_protocol_error_without_incident(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_PROTOCOL_ERROR",
            False,
        )
