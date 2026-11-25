"""Offline tests for centralized workspace upload security."""

import hashlib
import zipfile
from io import BytesIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image

from security.enforcement import (
    UploadRejectedError,
    VerifiedUpload,
)
from security.results import ScanResult, ScanStatus

from workspace.upload_security import (
    get_workspace_security_limit,
    inspect_workspace_upload,
)


MAX_BYTES = 10 * 1024 * 1024


def make_upload(
    name="document.txt",
    content=b"Controlled workspace security test.",
    content_type="text/plain",
):
    return SimpleUploadedFile(
        name,
        content,
        content_type=content_type,
    )


def make_verified(upload):
    position = upload.tell()

    try:
        upload.seek(0)
        content = upload.read()
    finally:
        upload.seek(position)

    return VerifiedUpload(
        content=content,
        result=ScanResult(
            status=ScanStatus.CLEAN,
            backend="controlled-workspace-test",
            reason_code="SCAN_CLEAN",
            sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
        ),
        name=upload.name,
        content_type=upload.content_type,
        charset=upload.charset,
    )


def make_image(extension, image_format, mime):
    buffer = BytesIO()

    Image.new(
        "RGB",
        (32, 32),
        color="blue",
    ).save(buffer, format=image_format)

    return make_upload(
        f"image.{extension}",
        buffer.getvalue(),
        mime,
    )


def make_zip(filename="document.txt"):
    buffer = BytesIO()

    with zipfile.ZipFile(
        buffer,
        "w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:
        archive.writestr(
            filename,
            "Controlled workspace archive test.",
        )

    return make_upload(
        "archive.zip",
        buffer.getvalue(),
        "application/zip",
    )


@override_settings(WORKSPACE_MAX_FILE_SIZE=MAX_BYTES)
class WorkspaceUploadSecurityTests(SimpleTestCase):

    def setUp(self):
        self.upload = make_upload()
        self.addCleanup(self.upload.close)

        patcher = patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_verified,
        )

        self.enforce = patcher.start()
        self.addCleanup(patcher.stop)

    def assert_rejected(self, upload, reason):
        with self.assertRaises(UploadRejectedError) as error:
            inspect_workspace_upload(upload)

        self.assertEqual(
            error.exception.result.reason_code,
            reason,
        )

        return error.exception

    def assert_approved(self, upload):
        with upload:
            verified = inspect_workspace_upload(upload)

            self.assertTrue(verified.result.is_clean)

            self.assertEqual(
                verified.size,
                upload.size,
            )

            self.assertEqual(
                verified.name,
                upload.name,
            )

    def test_configured_limit(self):
        self.assertEqual(
            get_workspace_security_limit(),
            MAX_BYTES,
        )

    def test_clean_text(self):
        self.assert_approved(make_upload())

    def test_clean_markdown(self):
        self.assert_approved(
            make_upload(
                "document.md",
                b"# Workspace document\n",
                "text/markdown",
            )
        )

    def test_clean_csv(self):
        self.assert_approved(
            make_upload(
                "document.csv",
                b"name,value\nexample,1\n",
                "text/csv",
            )
        )

    def test_pdf_header_accepted(self):
        # Existing validation checks the PDF header.
        self.assert_approved(
            make_upload(
                "document.pdf",
                b"%PDF-1.4\n%%EOF\n",
                "application/pdf",
            )
        )

    def test_clean_png(self):
        self.assert_approved(
            make_image("png", "PNG", "image/png")
        )

    def test_clean_jpg(self):
        self.assert_approved(
            make_image("jpg", "JPEG", "image/jpeg")
        )

    def test_clean_jpeg(self):
        self.assert_approved(
            make_image("jpeg", "JPEG", "image/jpeg")
        )

    def test_clean_webp(self):
        self.assert_approved(
            make_image("webp", "WEBP", "image/webp")
        )

    def test_clean_zip(self):
        self.assert_approved(make_zip())

    def test_disallowed_extension_rejected(self):
        with make_upload("document.exe") as upload:
            with self.assertRaises(ValidationError):
                inspect_workspace_upload(upload)

        self.enforce.assert_not_called()

    def test_invalid_pdf_rejected(self):
        with make_upload("document.pdf") as upload:
            with self.assertRaises(ValidationError):
                inspect_workspace_upload(upload)

        self.enforce.assert_not_called()

    def test_invalid_zip_rejected(self):
        with make_upload("archive.zip") as upload:
            with self.assertRaises(ValidationError):
                inspect_workspace_upload(upload)

        self.enforce.assert_not_called()

    def test_unsafe_zip_path_rejected(self):
        with make_zip("../outside.txt") as upload:
            with self.assertRaises(ValidationError):
                inspect_workspace_upload(upload)

        self.enforce.assert_not_called()

    def test_empty_upload_rejected(self):
        with make_upload(content=b"") as upload:
            self.assert_rejected(
                upload,
                "UPLOAD_INSPECTION_FAILED",
            )

        self.enforce.assert_not_called()

    def test_none_rejected(self):
        self.assert_rejected(
            None,
            "UPLOAD_INSPECTION_FAILED",
        )

        self.enforce.assert_not_called()

    def test_existing_filename_rejected(self):
        self.assert_rejected(
            "workspace_resources/existing.txt",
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

    def test_declared_oversized_file_rejected(self):
        self.upload.size = MAX_BYTES + 1

        self.assert_rejected(
            self.upload,
            "UPLOAD_SIZE_LIMIT_EXCEEDED",
        )

        self.enforce.assert_not_called()

    def test_actual_oversized_file_rejected(self):
        with make_upload(
            content=b"x" * (MAX_BYTES + 1)
        ) as upload:
            upload.size = 1

            self.assert_rejected(
                upload,
                "UPLOAD_SIZE_LIMIT_EXCEEDED",
            )

        self.enforce.assert_not_called()

    def test_exact_size_limit_accepted(self):
        with make_upload(
            content=b"x" * MAX_BYTES
        ) as upload:
            verified = inspect_workspace_upload(upload)

            self.assertEqual(
                verified.size,
                MAX_BYTES,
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

    def test_original_position_preserved(self):
        self.upload.seek(7)

        inspect_workspace_upload(self.upload)

        self.assertEqual(self.upload.tell(), 7)

    def test_original_stream_remains_open(self):
        inspect_workspace_upload(self.upload)

        self.assertFalse(self.upload.closed)

    def test_verified_fingerprint(self):
        verified = inspect_workspace_upload(self.upload)

        self.assertEqual(
            verified.result.sha256,
            hashlib.sha256(verified.content).hexdigest(),
        )

    def test_verified_snapshot_storage(self):
        verified = inspect_workspace_upload(self.upload)

        with verified.open_upload() as approved:
            self.assertEqual(
                approved.read(),
                verified.content,
            )

        self.assertTrue(approved.closed)

    def test_snapshot_independent_of_original(self):
        verified = inspect_workspace_upload(self.upload)
        expected = verified.content

        self.upload.seek(0)
        self.upload.write(b"modified")

        with verified.open_upload() as approved:
            self.assertEqual(
                approved.read(),
                expected,
            )

    def test_invalid_scanner_response_rejected(self):
        self.enforce.side_effect = None
        self.enforce.return_value = None

        self.assert_rejected(
            self.upload,
            "SCANNER_PROTOCOL_ERROR",
        )

    def test_verified_size_mismatch_rejected(self):
        with make_upload(
            content=b"short"
        ) as other:
            self.enforce.side_effect = None
            self.enforce.return_value = make_verified(other)

        self.assert_rejected(
            self.upload,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

    def test_verified_filename_mismatch_rejected(self):
        with make_upload(
            name="different.txt"
        ) as other:
            self.enforce.side_effect = None
            self.enforce.return_value = make_verified(other)

        self.assert_rejected(
            self.upload,
            "UPLOAD_INTEGRITY_MISMATCH",
        )

    def test_verified_content_revalidated(self):
        original = b"%PDF-1.4\n%%EOF\n"
        invalid = b"x" * len(original)

        with make_upload(
            "document.pdf",
            invalid,
            "application/pdf",
        ) as other:
            self.enforce.side_effect = None
            self.enforce.return_value = make_verified(other)

        with make_upload(
            "document.pdf",
            original,
            "application/pdf",
        ) as upload:
            with self.assertRaises(ValidationError):
                inspect_workspace_upload(upload)

    @override_settings(WORKSPACE_MAX_FILE_SIZE=1024)
    def test_smaller_configured_limit_enforced(self):
        with make_upload(
            content=b"x" * 1025
        ) as upload:
            self.assert_rejected(
                upload,
                "UPLOAD_SIZE_LIMIT_EXCEEDED",
            )

        self.enforce.assert_not_called()

    @override_settings(WORKSPACE_MAX_FILE_SIZE=0)
    def test_invalid_configured_limit(self):
        self.assert_rejected(
            self.upload,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.enforce.assert_not_called()

    @override_settings(
        WORKSPACE_MAX_FILE_SIZE=MAX_BYTES + 1
    )
    def test_limit_above_scanner_capacity_rejected(self):
        self.assert_rejected(
            self.upload,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.enforce.assert_not_called()

    def assert_scanner_rejection(
        self,
        status,
        reason,
        requires_incident,
        signature="",
    ):
        result = ScanResult(
            status=status,
            backend="controlled-workspace-test",
            reason_code=reason,
            signature=signature,
                     sha256="96fa31480e1415b772f1bf34de6399836f5a965bc2635496c0d900898a9cf22f" if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else "",
                     size_bytes=36 if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else 0,
        )

        self.enforce.side_effect = UploadRejectedError(
            result
        )

        error = self.assert_rejected(
            self.upload,
            reason,
        )

        self.assertEqual(
            error.requires_incident,
            requires_incident,
        )

        self.assertIs(error.result, result)

    def test_infected_file_rejected(self):
        self.assert_scanner_rejection(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            True,
            "Controlled.Test.Signature",
        )

    def test_suspicious_file_rejected(self):
        self.assert_scanner_rejection(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            True,
            "Controlled.Suspicious",
        )

    def test_scanner_unavailable(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
            False,
        )

    def test_scanner_timeout(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
            False,
        )

    def test_scanner_configuration_error(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_CONFIGURATION_ERROR",
            False,
        )

    def test_scanner_protocol_error(self):
        self.assert_scanner_rejection(
            ScanStatus.ERROR,
            "SCANNER_PROTOCOL_ERROR",
            False,
        )
