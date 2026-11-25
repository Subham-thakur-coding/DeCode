
"""
Offline tests for DeCode private screenshot storage.

No network requests or Appwrite credentials are required.
"""

import os
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.test import SimpleTestCase

from config.appwrite_storage import AppwritePrivateStorage
from support.storage import PrivateBugScreenshotStorage

from security.tests.approved_uploads import approved_fixture_file


class PrivateBugScreenshotStorageTests(SimpleTestCase):

    def test_local_storage_is_default(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "false"},
        ):
            storage = PrivateBugScreenshotStorage()

            self.assertFalse(storage.use_cloud_storage)
            self.assertIs(
                storage.active_storage,
                storage.local_storage,
            )

    def test_appwrite_requires_explicit_toggle(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            self.assertTrue(storage.use_cloud_storage)
            self.assertIs(
                storage.active_storage,
                storage.cloud_storage,
            )

    def test_appwrite_uses_support_namespace(self):
        storage = PrivateBugScreenshotStorage()

        self.assertIsInstance(
            storage.cloud_storage,
            AppwritePrivateStorage,
        )
        self.assertEqual(
            storage.cloud_storage.namespace,
            "support",
        )

    def test_explicit_location_overrides_cloud_toggle(self):
        with TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {"DECODE_USE_APPWRITE_STORAGE": "true"},
            ):
                storage = PrivateBugScreenshotStorage(
                    location=directory
                )

                self.assertFalse(storage.use_cloud_storage)
                self.assertIs(
                    storage.active_storage,
                    storage.local_storage,
                )

    def test_location_setter_preserves_existing_tests(self):
        with TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {"DECODE_USE_APPWRITE_STORAGE": "true"},
            ):
                storage = PrivateBugScreenshotStorage()
                storage.location = directory

                self.assertFalse(storage.use_cloud_storage)
                self.assertEqual(
                    storage.local_storage.location,
                    directory,
                )

    def test_no_public_url_in_local_mode(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "false"},
        ):
            storage = PrivateBugScreenshotStorage()

            with self.assertRaises(ValueError):
                storage.url("bug_reports/test/image.png")

    def test_no_public_url_in_cloud_mode(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with self.assertRaises(ValueError):
                storage.url("bug_reports/test/image.png")

    def test_local_round_trip(self):
        with TemporaryDirectory() as directory:
            storage = PrivateBugScreenshotStorage(
                location=directory
            )

            filename = storage.save(
                "bug_reports/test/screenshot.png",
                approved_fixture_file(ContentFile(b"test-image-content")),
            )

            self.assertTrue(storage.exists(filename))
            self.assertEqual(
                storage.size(filename),
                len(b"test-image-content"),
            )

            with storage.open(filename, "rb") as file:
                self.assertEqual(
                    file.read(),
                    b"test-image-content",
                )

            storage.delete(filename)
            self.assertFalse(storage.exists(filename))

    def test_cloud_save_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with patch.object(
                storage.cloud_storage,
                "save",
                return_value="bug_reports/test/image.png",
            ) as mocked_save:
                result = storage._save(
                    "bug_reports/test/image.png",
                    approved_fixture_file(ContentFile(b"image-data")),
                )

            self.assertEqual(
                result,
                "bug_reports/test/image.png",
            )
            mocked_save.assert_called_once()

    def test_cloud_open_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with patch.object(
                storage.cloud_storage,
                "open",
                return_value=ContentFile(b"image-data"),
            ) as mocked_open:
                with storage.open(
                    "bug_reports/test/image.png",
                    "rb",
                ) as file:
                    self.assertEqual(
                        file.read(),
                        b"image-data",
                    )

            mocked_open.assert_called_once_with(
                "bug_reports/test/image.png",
                mode="rb",
            )

    def test_cloud_delete_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with patch.object(
                storage.cloud_storage,
                "delete",
            ) as mocked_delete:
                storage.delete(
                    "bug_reports/test/image.png"
                )

            mocked_delete.assert_called_once_with(
                "bug_reports/test/image.png"
            )

    def test_cloud_exists_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with patch.object(
                storage.cloud_storage,
                "exists",
                return_value=True,
            ) as mocked_exists:
                self.assertTrue(
                    storage.exists(
                        "bug_reports/test/image.png"
                    )
                )

            mocked_exists.assert_called_once()

    def test_cloud_size_delegates_to_appwrite(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = PrivateBugScreenshotStorage()

            with patch.object(
                storage.cloud_storage,
                "size",
                return_value=1024,
            ) as mocked_size:
                self.assertEqual(
                    storage.size(
                        "bug_reports/test/image.png"
                    ),
                    1024,
                )

            mocked_size.assert_called_once()
