import gc
import hashlib
import weakref
from io import BytesIO
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from security.backends.clamav import ClamAVBackend
from security.enforcement import (
    UploadEnforcementService,
    UploadRejectedError,
    VerifiedUpload,
)
from security.results import ScanResult, ScanStatus
from security.services import UploadScanningService
from security.storage_approval import (
    StorageApprovalError,
    _IdentityRegistry,
    require_storage_approval,
)
from security.streams import (
    ReadOnlyUploadStream,
    VerifiedUploadedFile,
)


class StorageApprovalTests(SimpleTestCase):

    def setUp(self):
        self.content = b"Controlled storage approval test."

        self.result = ScanResult(
            status=ScanStatus.CLEAN,
            backend="controlled-test",
            reason_code="SCAN_CLEAN",
            sha256=hashlib.sha256(
                self.content
            ).hexdigest(),
            size_bytes=len(self.content),
        )

        self.scanning = UploadScanningService(
            ClamAVBackend()
        )

        self.service = UploadEnforcementService(
            self.scanning
        )

    def make_original(self):
        return SimpleUploadedFile(
            "resource.txt",
            self.content,
            content_type="text/plain",
        )

    def make_approved(self):
        with patch.object(
            self.scanning,
            "scan",
            return_value=self.result,
        ):
            return self.service.inspect(
                self.make_original()
            )

    def test_scanned_snapshot_approved(self):
        verified = self.make_approved()

        with verified.open_upload() as upload:
            approval = require_storage_approval(upload)

            self.assertEqual(
                approval.sha256,
                self.result.sha256,
            )

            self.assertEqual(
                approval.size_bytes,
                len(self.content),
            )

    def test_direct_snapshot_not_approved(self):
        verified = VerifiedUpload(
            content=self.content,
            result=self.result,
            name="resource.txt",
            content_type="text/plain",
        )

        with verified.open_upload() as upload:
            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_direct_verified_stream_rejected(self):
        upload = VerifiedUploadedFile(
            content=self.content,
            name="resource.txt",
        )

        try:
            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)
        finally:
            upload.close()

    def test_original_upload_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_storage_approval(
                self.make_original()
            )

    def test_content_file_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_storage_approval(
                ContentFile(self.content)
            )

    def test_none_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_storage_approval(None)

    def test_fingerprint_mismatch_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.file = ReadOnlyUploadStream(
                b"x" * len(self.content)
            )

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_size_mutation_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.size += 1

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_boolean_size_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.size = True

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_filename_mutation_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.name = "changed.txt"

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_content_type_mutation_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.content_type = "application/octet-stream"

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_charset_mutation_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.charset = "changed"

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_mutable_stream_replacement_rejected(self):
        with self.make_approved().open_upload() as upload:
            upload.file = BytesIO(self.content)

            with self.assertRaises(StorageApprovalError):
                require_storage_approval(upload)

    def test_closed_stream_rejected(self):
        upload = self.make_approved().create_upload()
        upload.close()

        with self.assertRaises(StorageApprovalError):
            require_storage_approval(upload)

    def test_cursor_preserved(self):
        with self.make_approved().open_upload() as upload:
            upload.seek(5)

            require_storage_approval(upload)

            self.assertEqual(upload.tell(), 5)

    def test_independent_approved_streams(self):
        verified = self.make_approved()

        with verified.open_upload() as first:
            with verified.open_upload() as second:
                self.assertEqual(
                    require_storage_approval(first),
                    require_storage_approval(second),
                )

                self.assertIsNot(first, second)

    def test_original_mutation_independent(self):
        original = self.make_original()

        with patch.object(
            self.scanning,
            "scan",
            return_value=self.result,
        ):
            verified = self.service.inspect(original)

        original.seek(0)
        original.write(b"changed")

        with verified.open_upload() as upload:
            require_storage_approval(upload)

            self.assertEqual(
                upload.read(),
                self.content,
            )

    def test_infected_scan_rejected(self):
        result = ScanResult(
            status=ScanStatus.INFECTED,
            backend="controlled-test",
            reason_code="MALWARE_DETECTED",
            signature="Controlled.Test",
        )

        with patch.object(
            self.scanning,
            "scan",
            return_value=result,
        ):
            with self.assertRaises(UploadRejectedError):
                self.service.inspect(
                    self.make_original()
                )

    def test_scanner_error_rejected(self):
        result = ScanResult(
            status=ScanStatus.ERROR,
            backend="controlled-test",
            reason_code="SCANNER_UNAVAILABLE",
        )

        with patch.object(
            self.scanning,
            "scan",
            return_value=result,
        ):
            with self.assertRaises(UploadRejectedError):
                self.service.inspect(
                    self.make_original()
                )

    def test_approval_survives_snapshot_cleanup(self):
        verified = self.make_approved()
        upload = verified.create_upload()

        try:
            reference = weakref.ref(verified)

            del verified
            gc.collect()

            self.assertIsNone(reference())

            require_storage_approval(upload)

        finally:
            upload.close()

    def test_registry_releases_dead_objects(self):
        registry = _IdentityRegistry()

        class Item:
            pass

        item = Item()
        identity = id(item)

        registry.register(item, "approval")

        self.assertEqual(
            registry.lookup(item),
            "approval",
        )

        reference = weakref.ref(item)

        del item
        gc.collect()

        self.assertIsNone(reference())

        self.assertNotIn(
            identity,
            registry._entries,
        )

    def test_registry_uses_identity(self):
        registry = _IdentityRegistry()

        class Item:
            def __eq__(self, other):
                return True

        first = Item()
        second = Item()

        registry.register(first, "approval")

        self.assertIsNone(
            registry.lookup(second)
        )
