import hashlib
from io import UnsupportedOperation

from django.core.files.uploadedfile import UploadedFile
from django.test import SimpleTestCase

from security.enforcement import VerifiedUpload
from security.results import ScanResult, ScanStatus
from security.streams import (
    ReadOnlyUploadStream,
    VerifiedUploadedFile,
)


class VerifiedStreamTests(SimpleTestCase):

    def setUp(self):
        self.content = b"DeCode verified snapshot integrity."

        self.verified = VerifiedUpload(
            content=self.content,
            result=ScanResult(
                status=ScanStatus.CLEAN,
                backend="controlled-test",
                reason_code="SCAN_CLEAN",
                sha256=hashlib.sha256(self.content).hexdigest(),
                size_bytes=len(self.content),
            ),
            name="resource.txt",
            content_type="text/plain",
            charset="utf-8",
        )

    def test_django_compatibility(self):
        with self.verified.open_upload() as upload:
            self.assertIsInstance(upload, UploadedFile)
            self.assertIsInstance(upload, VerifiedUploadedFile)
            self.assertIsInstance(upload.file, ReadOnlyUploadStream)

    def test_readable(self):
        with self.verified.open_upload() as upload:
            self.assertTrue(upload.readable())
            self.assertEqual(upload.read(), self.content)

    def test_not_writable(self):
        with self.verified.open_upload() as upload:
            self.assertFalse(upload.writable())

    def test_write_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.write(b"changed")

    def test_underlying_write_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.file.write(b"changed")

    def test_writelines_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.file.writelines([b"changed"])

    def test_truncate_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.file.truncate(1)

    def test_buffer_readonly(self):
        with self.verified.open_upload() as upload:
            with upload.file.getbuffer() as buffer:
                self.assertTrue(buffer.readonly)
                self.assertEqual(bytes(buffer), self.content)

                with self.assertRaises(TypeError):
                    buffer[0] = 0

    def test_reinitialization_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.file.__init__(b"changed")

    def test_state_replacement_rejected(self):
        with self.verified.open_upload() as upload:
            with self.assertRaises(UnsupportedOperation):
                upload.file.__setstate__((b"changed", 0, None))

    def test_write_modes_rejected(self):
        with self.verified.open_upload() as upload:
            for mode in ("w", "wb", "a", "ab", "r+", "rb+"):
                with self.subTest(mode=mode):
                    with self.assertRaises(UnsupportedOperation):
                        upload.open(mode)

    def test_binary_reopen(self):
        with self.verified.open_upload() as upload:
            upload.read(5)
            upload.open("rb")
            self.assertEqual(upload.tell(), 0)
            self.assertEqual(upload.read(), self.content)

    def test_seek_and_tell(self):
        with self.verified.open_upload() as upload:
            upload.seek(5)
            self.assertEqual(upload.tell(), 5)
            self.assertEqual(upload.read(), self.content[5:])

    def test_chunk_integrity(self):
        with self.verified.open_upload() as upload:
            upload.seek(5)
            self.assertEqual(
                b"".join(upload.chunks(chunk_size=4)),
                self.content,
            )

    def test_metadata(self):
        with self.verified.open_upload() as upload:
            self.assertEqual(upload.name, "resource.txt")
            self.assertEqual(upload.size, len(self.content))
            self.assertEqual(upload.content_type, "text/plain")
            self.assertEqual(upload.charset, "utf-8")

    def test_independent_streams(self):
        with self.verified.open_upload() as first:
            first.read(5)

            with self.verified.open_upload() as second:
                self.assertEqual(second.tell(), 0)
                self.assertEqual(second.read(), self.content)

    def test_context_cleanup(self):
        with self.verified.open_upload() as upload:
            self.assertFalse(upload.closed)

        self.assertTrue(upload.closed)

    def test_exception_cleanup(self):
        with self.assertRaises(RuntimeError):
            with self.verified.open_upload() as upload:
                raise RuntimeError("Controlled failure")

        self.assertTrue(upload.closed)

    def test_buffer_cleanup(self):
        with self.verified.open_upload() as upload:
            buffer = upload.file.getbuffer()

        try:
            self.assertTrue(upload.closed)
            self.assertEqual(bytes(buffer), self.content)
        finally:
            buffer.release()

    def test_fingerprint_integrity(self):
        with self.verified.open_upload() as upload:
            self.assertEqual(
                hashlib.sha256(upload.read()).hexdigest(),
                self.verified.result.sha256,
            )

    def test_mutable_content_rejected(self):
        with self.assertRaises(TypeError):
            ReadOnlyUploadStream(bytearray(self.content))
