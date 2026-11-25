
"""
Exact-filename workspace storage contract tests.

These tests define the behavior required by the durable
workspace upload journal.

The exact upload operation must:
- Preserve the requested storage path.
- Reject existing destinations without overwriting them.
- Reject unsafe paths and excessive filename lengths.
- Never silently rename a file.
- Support local and mocked Appwrite storage.

No live Appwrite requests are performed.
"""

import os
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.test import SimpleTestCase

from config.appwrite_storage import AppwritePrivateStorage
from workspace.storage import WorkspacePrivateStorage

from security.tests.approved_uploads import approved_fixture_file


class WorkspaceExactUploadTests(SimpleTestCase):

    def test_local_exact_upload_preserves_filename(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/exact.txt"
            payload = b"Exact workspace upload"

            result = storage.save_exact(
                name,
                approved_fixture_file(ContentFile(payload)),
            )

            self.assertEqual(result, name)
            self.assertTrue(storage.exists(name))

            with storage.open(name, "rb") as handle:
                self.assertEqual(
                    handle.read(),
                    payload,
                )

    def test_local_exact_upload_rejects_collision(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/existing.txt"
            original = b"Original private content"

            storage.save_exact(
                name,
                approved_fixture_file(ContentFile(original)),
            )

            with self.assertRaises(FileExistsError):
                storage.save_exact(
                    name,
                    approved_fixture_file(ContentFile(b"Replacement content")),
                )

            with storage.open(name, "rb") as handle:
                self.assertEqual(
                    handle.read(),
                    original,
                )

    def test_exact_upload_rejects_unsafe_paths(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            invalid_names = [
                "",
                "/projects/42/resources/file.txt",
                "../secret.txt",
                "projects/../secret.txt",
                "projects/42/../../secret.txt",
                "projects\\42\\resources\\file.txt",
                "projects/42/resources/./file.txt",
                "projects/42/resources//file.txt",
                "other/42/resources/file.txt",
                "C:/projects/42/resources/file.txt",
            ]

            for name in invalid_names:
                with self.subTest(name=name):
                    with self.assertRaises(
                        SuspiciousFileOperation
                    ):
                        storage.save_exact(
                            name,
                            approved_fixture_file(ContentFile(b"test")),
                        )

    def test_exact_upload_rejects_excessive_name_length(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = (
                "projects/42/resources/"
                + ("a" * 500)
                + ".txt"
            )

            with self.assertRaises(
                SuspiciousFileOperation
            ):
                storage.save_exact(
                    name,
                    approved_fixture_file(ContentFile(b"test")),
                )

    def test_cloud_exact_upload_preserves_filename(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            name = "projects/42/resources/exact.txt"
            client = MagicMock()

            client.file_exists.return_value = False
            client.MAX_UPLOAD_SIZE = 10 * 1024 * 1024
            client.upload_stream.return_value = {
                "$id": storage.cloud_storage._file_id(name),
            }

            with patch.object(
                AppwritePrivateStorage,
                "client",
                new_callable=lambda: property(
                    lambda self: client
                ),
            ):
                result = storage.save_exact(
                    name,
                    approved_fixture_file(ContentFile(b"Cloud exact upload")),
                )

            self.assertEqual(result, name)
            client.upload_stream.assert_called_once()

    def test_cloud_exact_upload_rejects_collision(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            name = "projects/42/resources/existing.txt"
            client = MagicMock()

            client.file_exists.return_value = True

            with patch.object(
                AppwritePrivateStorage,
                "client",
                new_callable=lambda: property(
                    lambda self: client
                ),
            ):
                with self.assertRaises(FileExistsError):
                    storage.save_exact(
                        name,
                        approved_fixture_file(ContentFile(b"Do not overwrite")),
                    )

            client.upload_stream.assert_not_called()

    def test_cloud_exact_upload_never_renames(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            name = "projects/42/resources/exact.txt"
            client = MagicMock()

            client.file_exists.return_value = False
            client.MAX_UPLOAD_SIZE = 10 * 1024 * 1024
            client.upload_stream.return_value = {
                "$id": storage.cloud_storage._file_id(name),
            }

            with patch.object(
                storage.cloud_storage,
                "get_available_name",
                side_effect=AssertionError(
                    "Exact uploads must not rename files."
                ),
            ):
                with patch.object(
                    AppwritePrivateStorage,
                    "client",
                    new_callable=lambda: property(
                        lambda self: client
                    ),
                ):
                    result = storage.save_exact(
                        name,
                        approved_fixture_file(ContentFile(b"Exact upload")),
                    )

            self.assertEqual(result, name)

    def test_exact_upload_rejects_empty_filename(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            with self.assertRaises(
                SuspiciousFileOperation
            ):
                storage.save_exact(
                    "",
                    approved_fixture_file(ContentFile(b"test")),
                )
