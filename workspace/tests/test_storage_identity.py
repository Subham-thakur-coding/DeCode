
"""
Automated tests for DeCode workspace storage identities.

These tests do not connect to Appwrite, delete physical files,
or modify existing workspace resources.
"""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import SuspiciousFileOperation
from django.test import SimpleTestCase

from workspace.services.storage_identity import (
    get_workspace_storage_identity,
    validate_workspace_storage_name,
    workspace_storage_identity_matches,
)
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_deletion_models import StorageDeletionTask


class WorkspaceStorageNameTests(SimpleTestCase):

    def test_valid_workspace_filename(self):
        name = "projects/123/resources/example.pdf"

        self.assertEqual(
            validate_workspace_storage_name(name),
            name,
        )

    def test_valid_nested_filename(self):
        name = "projects/123/resources/folder/example.txt"

        self.assertEqual(
            validate_workspace_storage_name(name),
            name,
        )

    def test_invalid_names_are_rejected(self):
        invalid_names = [
            "",
            None,
            "/projects/123/resources/example.pdf",
            "../projects/123/resources/example.pdf",
            "projects/../secret.txt",
            "projects//123/resources/example.pdf",
            "projects/./123/resources/example.pdf",
            "projects\\123\\resources\\example.pdf",
            "C:/projects/123/resources/example.pdf",
            "other/123/resources/example.pdf",
            "projects/123/resources/example\x00.pdf",
        ]

        for name in invalid_names:
            with self.subTest(name=name):
                with self.assertRaises(
                    SuspiciousFileOperation
                ):
                    validate_workspace_storage_name(name)


class LocalWorkspaceStorageIdentityTests(SimpleTestCase):

    def test_same_local_root_has_stable_identity(self):
        with TemporaryDirectory() as root:
            first_storage = WorkspacePrivateStorage(
                location=root
            )
            second_storage = WorkspacePrivateStorage(
                location=root
            )

            first = get_workspace_storage_identity(
                storage=first_storage
            )
            second = get_workspace_storage_identity(
                storage=second_storage
            )

            self.assertEqual(first, second)
            self.assertEqual(
                first[0],
                StorageDeletionTask.StorageBackend.LOCAL,
            )
            self.assertTrue(
                first[1].startswith("v1:")
            )

    def test_different_local_roots_have_different_identities(self):
        with TemporaryDirectory() as first_root:
            with TemporaryDirectory() as second_root:
                first = get_workspace_storage_identity(
                    storage=WorkspacePrivateStorage(
                        location=first_root
                    )
                )
                second = get_workspace_storage_identity(
                    storage=WorkspacePrivateStorage(
                        location=second_root
                    )
                )

                self.assertNotEqual(
                    first[1],
                    second[1],
                )

    def test_matching_local_identity(self):
        with TemporaryDirectory() as root:
            storage = WorkspacePrivateStorage(
                location=root
            )

            backend, identity = (
                get_workspace_storage_identity(
                    storage=storage
                )
            )

            self.assertTrue(
                workspace_storage_identity_matches(
                    storage_backend=backend,
                    storage_identity=identity,
                    storage=storage,
                )
            )

    def test_mismatched_local_identity(self):
        with TemporaryDirectory() as first_root:
            with TemporaryDirectory() as second_root:
                first_storage = WorkspacePrivateStorage(
                    location=first_root
                )
                second_storage = WorkspacePrivateStorage(
                    location=second_root
                )

                backend, identity = (
                    get_workspace_storage_identity(
                        storage=first_storage
                    )
                )

                self.assertFalse(
                    workspace_storage_identity_matches(
                        storage_backend=backend,
                        storage_identity=identity,
                        storage=second_storage,
                    )
                )

    def test_appwrite_backend_cannot_match_local_storage(self):
        with TemporaryDirectory() as root:
            storage = WorkspacePrivateStorage(
                location=root
            )

            _, identity = get_workspace_storage_identity(
                storage=storage
            )

            self.assertFalse(
                workspace_storage_identity_matches(
                    storage_backend=(
                        StorageDeletionTask.StorageBackend.APPWRITE
                    ),
                    storage_identity=identity,
                    storage=storage,
                )
            )

    def test_invalid_storage_instance_is_rejected(self):
        with self.assertRaises(TypeError):
            get_workspace_storage_identity(
                storage=object()
            )


class AppwriteWorkspaceStorageIdentityTests(SimpleTestCase):

    APPWRITE_CONFIG = {
        "APPWRITE_ENDPOINT": "https://example.test/v1",
        "APPWRITE_PROJECT_ID": "decode-test-project",
        "APPWRITE_API_KEY": "test-secret-key",
        "APPWRITE_PRIVATE_BUCKET_ID": "decode-test-bucket",
        "DECODE_USE_APPWRITE_STORAGE": "true",
    }

    def test_appwrite_identity_is_stable(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            first = get_workspace_storage_identity()
            second = get_workspace_storage_identity()

            self.assertEqual(first, second)
            self.assertEqual(
                first[0],
                StorageDeletionTask.StorageBackend.APPWRITE,
            )

    def test_appwrite_bucket_change_changes_identity(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            original = get_workspace_storage_identity()

        changed_config = {
            **self.APPWRITE_CONFIG,
            "APPWRITE_PRIVATE_BUCKET_ID": "different-test-bucket",
        }

        with patch.dict(
            "os.environ",
            changed_config,
        ):
            changed = get_workspace_storage_identity()

        self.assertNotEqual(
            original[1],
            changed[1],
        )

    def test_appwrite_project_change_changes_identity(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            original = get_workspace_storage_identity()

        changed_config = {
            **self.APPWRITE_CONFIG,
            "APPWRITE_PROJECT_ID": "different-test-project",
        }

        with patch.dict(
            "os.environ",
            changed_config,
        ):
            changed = get_workspace_storage_identity()

        self.assertNotEqual(
            original[1],
            changed[1],
        )

    def test_appwrite_api_key_is_not_part_of_identity(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            original = get_workspace_storage_identity()

        changed_config = {
            **self.APPWRITE_CONFIG,
            "APPWRITE_API_KEY": "different-test-secret",
        }

        with patch.dict(
            "os.environ",
            changed_config,
        ):
            changed = get_workspace_storage_identity()

        self.assertEqual(
            original,
            changed,
        )

        self.assertNotIn(
            "test-secret-key",
            original[1],
        )

    def test_appwrite_identity_matches_same_destination(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            backend, identity = (
                get_workspace_storage_identity()
            )

            self.assertTrue(
                workspace_storage_identity_matches(
                    storage_backend=backend,
                    storage_identity=identity,
                )
            )

    def test_appwrite_identity_rejects_changed_destination(self):
        with patch.dict(
            "os.environ",
            self.APPWRITE_CONFIG,
        ):
            backend, identity = (
                get_workspace_storage_identity()
            )

        changed_config = {
            **self.APPWRITE_CONFIG,
            "APPWRITE_PRIVATE_BUCKET_ID": "different-test-bucket",
        }

        with patch.dict(
            "os.environ",
            changed_config,
        ):
            self.assertFalse(
                workspace_storage_identity_matches(
                    storage_backend=backend,
                    storage_identity=identity,
                )
            )
