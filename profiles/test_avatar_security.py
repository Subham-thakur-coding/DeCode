"""Tests for centralized developer avatar inspection."""

import hashlib
from io import BytesIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image

from profiles.avatar_security import (
    MAX_AVATAR_BYTES,
    inspect_avatar_upload,
)
from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
)
from security.results import ScanResult, ScanStatus


def make_avatar():
    buffer = BytesIO()

    Image.new(
        "RGB",
        (32, 32),
        color="blue",
    ).save(buffer, format="PNG")

    return SimpleUploadedFile(
        "avatar.png",
        buffer.getvalue(),
        content_type="image/png",
    )


def make_verified(upload):
    from security.tests.approved_uploads import (
        make_approved_upload,
    )

    return make_approved_upload(upload)


class AvatarSecurityTests(SimpleTestCase):

    def setUp(self):
        self.avatar = make_avatar()
        self.addCleanup(self.avatar.close)

        self.patcher = patch(
            "profiles.avatar_security.enforce_upload"
        )

        self.enforce = self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.enforce.side_effect = make_verified

    def test_clean_avatar_approved(self):
        verified = inspect_avatar_upload(self.avatar)

        self.assertTrue(verified.result.is_clean)
        self.enforce.assert_called_once_with(self.avatar)

    def test_verified_content_matches_original(self):
        expected = self.avatar.read()

        verified = inspect_avatar_upload(self.avatar)

        self.assertEqual(verified.content, expected)

    def test_original_position_preserved(self):
        self.avatar.seek(7)

        inspect_avatar_upload(self.avatar)

        self.assertEqual(self.avatar.tell(), 7)

    def test_original_stream_remains_open(self):
        inspect_avatar_upload(self.avatar)

        self.assertFalse(self.avatar.closed)

    def test_filename_preserved(self):
        verified = inspect_avatar_upload(self.avatar)

        self.assertEqual(verified.name, "avatar.png")

    def test_content_type_preserved(self):
        verified = inspect_avatar_upload(self.avatar)

        self.assertEqual(verified.content_type, "image/png")

    def test_verified_storage_stream(self):
        verified = inspect_avatar_upload(self.avatar)

        with verified.open_upload() as approved:
            self.assertEqual(
                approved.read(),
                verified.content,
            )

        self.assertTrue(approved.closed)

    def test_snapshot_independent_of_original(self):
        verified = inspect_avatar_upload(self.avatar)

        self.avatar.seek(0)
        self.avatar.write(b"changed")

        with verified.open_upload() as approved:
            self.assertEqual(
                approved.read(),
                verified.content,
            )

    def test_existing_filename_not_scanned(self):
        with self.assertRaises(UploadRejectedError):
            inspect_avatar_upload("developer_avatars/old.png")

        self.enforce.assert_not_called()

    def test_none_rejected(self):
        with self.assertRaises(UploadRejectedError):
            inspect_avatar_upload(None)

        self.enforce.assert_not_called()

    def test_empty_upload_rejected(self):
        with SimpleUploadedFile(
            "empty.png",
            b"",
            content_type="image/png",
        ) as upload:
            with self.assertRaises(UploadRejectedError):
                inspect_avatar_upload(upload)

        self.enforce.assert_not_called()

    def test_declared_oversized_upload_rejected(self):
        self.avatar.size = MAX_AVATAR_BYTES + 1

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertEqual(
            error.exception.result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.enforce.assert_not_called()

    def test_actual_oversized_upload_rejected(self):
        with SimpleUploadedFile(
            "large.png",
            b"x" * (MAX_AVATAR_BYTES + 1),
            content_type="image/png",
        ) as upload:
            upload.size = 1

            with self.assertRaises(UploadRejectedError) as error:
                inspect_avatar_upload(upload)

        self.assertEqual(
            error.exception.result.reason_code,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.enforce.assert_not_called()

    def test_exact_size_limit_accepted(self):
        with SimpleUploadedFile(
            "boundary.png",
            b"x" * MAX_AVATAR_BYTES,
            content_type="image/png",
        ) as upload:
            verified = inspect_avatar_upload(upload)

        self.assertEqual(
            verified.size,
            MAX_AVATAR_BYTES,
        )

    def test_size_mismatch_rejected(self):
        self.avatar.size += 1

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertEqual(
            error.exception.result.reason_code,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

        self.enforce.assert_not_called()

    def test_closed_upload_rejected(self):
        self.avatar.close()

        with self.assertRaises(UploadRejectedError):
            inspect_avatar_upload(self.avatar)

        self.enforce.assert_not_called()

    def test_invalid_scanner_response_rejected(self):
        self.enforce.side_effect = None
        self.enforce.return_value = None

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertEqual(
            error.exception.result.reason_code,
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

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertEqual(
            error.exception.result.reason_code,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

    def test_infected_avatar_rejected(self):
        result = ScanResult(
            status=ScanStatus.INFECTED,
            backend="controlled-test",
            reason_code="MALWARE_DETECTED",
            signature="Controlled.Test",
        )

        self.enforce.side_effect = UploadRejectedError(result)

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertTrue(error.exception.requires_incident)
        self.assertEqual(error.exception.result, result)

    def test_suspicious_avatar_rejected(self):
        result = ScanResult(
            status=ScanStatus.SUSPICIOUS,
            backend="controlled-test",
            reason_code="SUSPICIOUS_CONTENT",
        )

        self.enforce.side_effect = UploadRejectedError(result)

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertTrue(error.exception.requires_incident)

    def test_scanner_unavailable_rejected_without_incident(self):
        result = ScanResult(
            status=ScanStatus.ERROR,
            backend="controlled-test",
            reason_code="SCANNER_UNAVAILABLE",
        )

        self.enforce.side_effect = UploadRejectedError(result)

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertFalse(error.exception.requires_incident)

    def test_configuration_error_rejected_without_incident(self):
        result = ScanResult(
            status=ScanStatus.ERROR,
            backend="controlled-test",
            reason_code="SCANNER_CONFIGURATION_ERROR",
        )

        self.enforce.side_effect = UploadRejectedError(result)

        with self.assertRaises(UploadRejectedError) as error:
            inspect_avatar_upload(self.avatar)

        self.assertFalse(error.exception.requires_incident)
