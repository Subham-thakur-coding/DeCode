
"""
Automated tests for DeCode private workspace storage.

These tests verify:
- Local storage is the default
- Appwrite is enabled only through an explicit toggle
- Explicit local locations override cloud mode
- Private files never expose public URLs
- Cloud filenames use safe POSIX paths
- Cloud storage operations delegate correctly

No live Appwrite requests are performed.
"""

import os
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.test import SimpleTestCase

from config.appwrite_storage import AppwritePrivateStorage
from workspace.storage import WorkspacePrivateStorage

from security.tests.approved_uploads import approved_fixture_file


class WorkspacePrivateStorageTests(SimpleTestCase):

    def test_local_storage_is_default(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "false"},
        ):
            storage = WorkspacePrivateStorage()

            self.assertFalse(storage.use_cloud_storage)

    def test_cloud_toggle_selects_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            self.assertTrue(storage.use_cloud_storage)
            self.assertIsInstance(
                storage.active_storage,
                AppwritePrivateStorage,
            )

    def test_cloud_namespace_is_workspace(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            self.assertEqual(
                storage.cloud_storage.namespace,
                "workspace",
            )

    def test_explicit_location_forces_local_storage(self):
        with TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {"DECODE_USE_APPWRITE_STORAGE": "true"},
            ):
                storage = WorkspacePrivateStorage(
                    location=directory,
                )

                self.assertFalse(
                    storage.use_cloud_storage
                )

                self.assertEqual(
                    str(storage.local_storage.location),
                    directory,
                )

    def test_local_storage_has_no_public_url(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "false"},
        ):
            storage = WorkspacePrivateStorage()

            with self.assertRaises(ValueError):
                storage.url("private.txt")

    def test_cloud_storage_has_no_public_url(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            with self.assertRaises(ValueError):
                storage.url("private.txt")

    def test_valid_cloud_filename_is_preserved(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = (
                "projects/1/resources/"
                "document.txt"
            )

            self.assertEqual(
                storage.generate_filename(filename),
                filename,
            )

    def test_cloud_rejects_parent_traversal(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            for filename in [
                "../secret.txt",
                "projects/../secret.txt",
                "projects/../../secret.txt",
            ]:
                with self.subTest(filename=filename):
                    with self.assertRaises(
                        SuspiciousFileOperation
                    ):
                        storage.generate_filename(
                            filename
                        )

    def test_cloud_rejects_windows_separators(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            with self.assertRaises(
                SuspiciousFileOperation
            ):
                storage.generate_filename(
                    "projects\\secret.txt"
                )

    def test_cloud_rejects_absolute_paths(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            with self.assertRaises(
                SuspiciousFileOperation
            ):
                storage.generate_filename(
                    "/private.txt"
                )

    def test_local_file_round_trip(self):
        with TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {"DECODE_USE_APPWRITE_STORAGE": "false"},
            ):
                storage = WorkspacePrivateStorage(
                    location=directory,
                )

                payload = b"DeCode private workspace file"

                name = storage.save(
                    "test-file.txt",
                    approved_fixture_file(ContentFile(payload)),
                )

                try:
                    self.assertTrue(
                        storage.exists(name)
                    )

                    self.assertEqual(
                        storage.size(name),
                        len(payload),
                    )

                    with storage.open(name, "rb") as handle:
                        self.assertEqual(
                            handle.read(),
                            payload,
                        )

                finally:
                    storage.delete(name)

                self.assertFalse(
                    storage.exists(name)
                )

    def test_cloud_save_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = "projects/1/resources/test.txt"
            content = approved_fixture_file(ContentFile(b"test"))

            with patch.object(
                storage.cloud_storage,
                "_save",
                return_value=filename,
            ) as mocked_save:
                result = storage._save(
                    filename,
                    content,
                )

            self.assertEqual(result, filename)
            from security.storage_approval import require_storage_approval
            mocked_save.assert_called_once()
            args, kwargs = mocked_save.call_args
            self.assertEqual(len(args), 2)
            self.assertEqual(kwargs, {})
            self.assertEqual(args[0], filename)
            canonical = args[1]
            self.addCleanup(canonical.close)
            self.assertIsNot(canonical, content)
            self.assertIsNot(canonical.file, content.file)
            self.assertEqual(
                require_storage_approval(canonical),
                require_storage_approval(content),
            )
            self.assertEqual(
                canonical.file.getvalue(),
                content.file.getvalue(),
            )

    def test_cloud_open_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = "projects/1/resources/test.txt"

            with patch.object(
                storage.cloud_storage,
                "open",
                return_value=ContentFile(b"test"),
            ) as mocked_open:
                with storage.open(filename, "rb") as handle:
                    self.assertEqual(
                        handle.read(),
                        b"test",
                    )

            mocked_open.assert_called_once_with(
                filename,
                "rb",
            )

    def test_cloud_delete_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = "projects/1/resources/test.txt"

            with patch.object(
                storage.cloud_storage,
                "delete",
            ) as mocked_delete:
                storage.delete(filename)

            mocked_delete.assert_called_once_with(
                filename
            )

    def test_cloud_exists_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = "projects/1/resources/test.txt"

            with patch.object(
                storage.cloud_storage,
                "exists",
                return_value=True,
            ) as mocked_exists:
                self.assertTrue(
                    storage.exists(filename)
                )

            mocked_exists.assert_called_once_with(
                filename
            )

    def test_cloud_size_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            filename = "projects/1/resources/test.txt"

            with patch.object(
                storage.cloud_storage,
                "size",
                return_value=123,
            ) as mocked_size:
                self.assertEqual(
                    storage.size(filename),
                    123,
                )

            mocked_size.assert_called_once_with(
                filename
            )
