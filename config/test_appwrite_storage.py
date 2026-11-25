
"""
Automated regression tests for DeCode Appwrite storage.

All Appwrite operations are mocked. No network access,
credentials, or real cloud storage are required.
"""

from unittest import TestCase
from unittest.mock import MagicMock, patch

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile

from config.appwrite_client import AppwriteAPIError
from config.appwrite_storage import AppwritePrivateStorage

from security.tests.approved_uploads import approved_fixture_file


class AppwriteStorageTests(TestCase):

    def setUp(self):
        self.storage = AppwritePrivateStorage(
            namespace="workspace"
        )

    def test_valid_namespaces(self):
        for namespace in ("avatars", "workspace", "support"):
            storage = AppwritePrivateStorage(
                namespace=namespace
            )
            self.assertEqual(storage.namespace, namespace)

    def test_invalid_namespace(self):
        with self.assertRaises(ValueError):
            AppwritePrivateStorage(namespace="invalid")

    def test_deterministic_file_ids(self):
        name = "projects/example.txt"

        first = self.storage._file_id(name)
        second = self.storage._file_id(name)

        self.assertEqual(first, second)
        self.assertLessEqual(len(first), 36)
        self.assertTrue(first.startswith("ws_"))

    def test_namespace_separation(self):
        name = "example.txt"

        ids = {
            AppwritePrivateStorage(namespace=namespace)._file_id(name)
            for namespace in ("avatars", "workspace", "support")
        }

        self.assertEqual(len(ids), 3)

    def test_reject_unsafe_paths(self):
        unsafe = [
            "",
            "/absolute.txt",
            "../secret.txt",
            "folder/../secret.txt",
            "folder//file.txt",
            "folder/./file.txt",
            "folder\\file.txt",
            "folder/\x00file.txt",
        ]

        for name in unsafe:
            with self.subTest(name=name):
                with self.assertRaises(SuspiciousFileOperation):
                    self.storage._normalize_name(name)

    def test_accept_valid_paths(self):
        valid = [
            "example.txt",
            "projects/example.txt",
            "projects/123/report.pdf",
            "developer_avatars/profile.webp",
        ]

        for name in valid:
            with self.subTest(name=name):
                self.assertEqual(
                    self.storage._normalize_name(name),
                    name,
                )

    def test_windows_safe_filename_collision(self):
        checked = []

        def fake_exists(name):
            checked.append(name)
            return len(checked) == 1

        with patch.object(
            self.storage,
            "exists",
            side_effect=fake_exists,
        ):
            result = self.storage.get_available_name(
                "projects/example.txt"
            )

        self.assertNotEqual(
            result,
            "projects/example.txt",
        )
        self.assertTrue(result.startswith("projects/"))
        self.assertTrue(result.endswith(".txt"))
        self.assertNotIn("\\", result)

    def test_filename_max_length(self):
        with patch.object(
            self.storage,
            "exists",
            side_effect=[True, False],
        ):
            result = self.storage.get_available_name(
                "projects/verylongfilename.txt",
                max_length=25,
            )

        self.assertLessEqual(len(result), 25)

    def test_reject_filename_exceeding_max_length(self):
        with self.assertRaises(SuspiciousFileOperation):
            self.storage.get_available_name(
                "projects/verylongfilename.txt",
                max_length=10,
            )

    def test_private_url_is_unavailable(self):
        with self.assertRaises(ValueError):
            self.storage.url("example.txt")

    def test_file_exists(self):
        client = MagicMock()
        client.file_exists.return_value = True

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            self.assertTrue(
                self.storage.exists("example.txt")
            )

    def test_file_size(self):
        client = MagicMock()
        client.get_file.return_value = {
            "sizeOriginal": 1234,
        }

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            self.assertEqual(
                self.storage.size("example.txt"),
                1234,
            )

    def test_missing_file_open(self):
        client = MagicMock()
        client.download_file.side_effect = AppwriteAPIError(
            "Not found",
            status_code=404,
        )

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            with self.assertRaises(FileNotFoundError):
                self.storage.open("missing.txt", "rb")

    def test_private_file_read(self):
        client = MagicMock()
        client.download_file.return_value = b"test content"

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            with self.storage.open("example.txt", "rb") as file:
                self.assertEqual(
                    file.read(),
                    b"test content",
                )

    def test_delete_missing_file(self):
        client = MagicMock()
        client.delete_file.side_effect = AppwriteAPIError(
            "Not found",
            status_code=404,
        )

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            self.storage.delete("missing.txt")

    def test_save_file(self):
        client = MagicMock()
        client.file_exists.return_value = False
        client.MAX_UPLOAD_SIZE = 10 * 1024 * 1024

        name = "projects/example.txt"
        expected_id = self.storage._file_id(name)

        client.upload_stream.return_value = {
            "$id": expected_id,
        }

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            result = self.storage.save(
                name,
                approved_fixture_file(ContentFile(b"test content")),
            )

        self.assertEqual(result, name)
        client.upload_stream.assert_called_once()

    def test_reject_oversized_upload(self):
        client = MagicMock()
        client.file_exists.return_value = False
        client.MAX_UPLOAD_SIZE = 4

        with patch.object(
            AppwritePrivateStorage,
            "client",
            new_callable=lambda: property(
                lambda self: client
            ),
        ):
            with self.assertRaises(ValueError):
                self.storage.save(
                    "example.txt",
                    approved_fixture_file(ContentFile(b"too large")),
                )


if __name__ == "__main__":
    import unittest
    unittest.main()
