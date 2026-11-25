from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from security.canonical_storage import create_canonical_upload
from security.storage_approval import (
    StorageApprovalError,
    require_storage_approval,
)
from security.tests.approved_uploads import approved_fixture_file


class CanonicalStorageTests(SimpleTestCase):
    payload = b"Verified canonical storage content."

    def make_upload(self):
        upload = approved_fixture_file(self.payload)
        self.addCleanup(upload.close)
        return upload

    def canonicalize(self, upload):
        canonical = create_canonical_upload(upload)
        self.addCleanup(canonical.close)
        return canonical

    def test_exact_content(self):
        canonical = self.canonicalize(self.make_upload())
        self.assertEqual(canonical.read(), self.payload)

    def test_independent_stream(self):
        upload = self.make_upload()
        canonical = self.canonicalize(upload)

        self.assertIsNot(upload, canonical)
        self.assertIsNot(upload.file, canonical.file)

    def test_approval_preserved(self):
        upload = self.make_upload()
        canonical = self.canonicalize(upload)

        self.assertEqual(
            require_storage_approval(upload),
            require_storage_approval(canonical),
        )

    def test_original_cursor_preserved(self):
        upload = self.make_upload()
        upload.seek(5)

        canonical = self.canonicalize(upload)

        self.assertEqual(upload.tell(), 5)
        self.assertEqual(canonical.tell(), 0)

    def test_read_property_cannot_be_overridden(self):
        upload = self.make_upload()

        with self.assertRaises(AttributeError):
            upload.read = lambda *args: b"substituted"

        canonical = self.canonicalize(upload)

        self.assertEqual(canonical.read(), self.payload)

    def test_overridden_chunks_ignored(self):
        upload = self.make_upload()
        upload.chunks = lambda *args: iter([b"substituted"])

        canonical = self.canonicalize(upload)

        self.assertEqual(
            b"".join(canonical.chunks()),
            self.payload,
        )

    def test_underlying_read_override_ignored(self):
        upload = self.make_upload()
        upload.file.read = lambda *args: b"substituted"

        canonical = self.canonicalize(upload)

        self.assertEqual(canonical.read(), self.payload)

    def test_unapproved_upload_rejected(self):
        with SimpleUploadedFile(
            "raw.txt", self.payload
        ) as upload:
            with self.assertRaises(StorageApprovalError):
                create_canonical_upload(upload)

    def test_closed_upload_rejected(self):
        upload = self.make_upload()
        upload.close()

        with self.assertRaises(StorageApprovalError):
            create_canonical_upload(upload)

    def test_modified_metadata_rejected(self):
        upload = self.make_upload()
        upload.name = "different.txt"

        with self.assertRaises(StorageApprovalError):
            create_canonical_upload(upload)

    def test_original_close_does_not_close_canonical(self):
        upload = self.make_upload()
        canonical = self.canonicalize(upload)

        upload.close()

        self.assertFalse(canonical.closed)
        self.assertEqual(canonical.read(), self.payload)

    def test_canonical_close_does_not_close_original(self):
        upload = self.make_upload()
        canonical = self.canonicalize(upload)

        canonical.close()

        self.assertFalse(upload.closed)
        self.assertEqual(upload.read(), self.payload)
