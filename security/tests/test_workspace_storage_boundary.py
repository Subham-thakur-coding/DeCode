from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from config.appwrite_storage import AppwritePrivateStorage
from workspace.storage import WorkspacePrivateStorage
from security.storage_approval import StorageApprovalError
from security.tests.approved_uploads import make_approved_upload


class WorkspaceStorageBoundaryTests(SimpleTestCase):

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.directory.name
        )

    def make_upload(self):
        return SimpleUploadedFile(
            "resource.txt",
            b"Controlled workspace storage test.",
            content_type="text/plain",
        )

    def test_unapproved_standard_save(self):
        with self.make_upload() as upload:
            with self.assertRaises(StorageApprovalError):
                self.storage.save("resource.txt", upload)

    def test_unapproved_exact_save(self):
        with self.make_upload() as upload:
            with self.assertRaises(StorageApprovalError):
                self.storage.save_exact("resource.txt", upload)

    def test_unapproved_local_exact_save(self):
        with self.make_upload() as upload:
            with self.assertRaises(StorageApprovalError):
                self.storage._save_local_exact(
                    "resource.txt", upload
                )

    def test_approved_standard_save(self):
        with self.make_upload() as original:
            verified = make_approved_upload(original)

        with verified.open_upload() as upload:
            name = self.storage.save(
                "resource.txt", upload
            )

        with self.storage.open(name, "rb") as saved:
            self.assertEqual(saved.read(), verified.content)

    def test_approved_local_exact_save(self):
        with self.make_upload() as original:
            verified = make_approved_upload(original)

        with verified.open_upload() as upload:
            upload.seek(5)

            name = self.storage._save_local_exact(
                "resource.txt", upload
            )

        with self.storage.open(name, "rb") as saved:
            self.assertEqual(saved.read(), verified.content)

    def test_appwrite_namespaces_reject_unapproved_files(self):
        for namespace in ("avatars", "support", "workspace"):
            with self.subTest(namespace=namespace):
                storage = AppwritePrivateStorage(
                    namespace=namespace
                )

                with self.make_upload() as upload:
                    with self.assertRaises(StorageApprovalError):
                        storage._save("resource.txt", upload)
