from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from projects.models import Project
from workspace.models import WorkspaceResource
from workspace.services.storage_identity import (
    get_workspace_storage_identity,
)
from workspace.storage import WorkspacePrivateStorage

from security.tests.approved_uploads import approved_fixture_file


User = get_user_model()


class WorkspaceResourceStorageIdentityTests(TestCase):

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        self.field = WorkspaceResource._meta.get_field("file")

        storage_patcher = patch.object(
            self.field,
            "storage",
            self.storage,
        )
        storage_patcher.start()
        self.addCleanup(storage_patcher.stop)

        self.owner = User.objects.create_user(
            email="storage-identity-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Storage Identity Test Project",
            description="Storage identity integration tests.",
        )

    def create_resource(self, filename="document.txt"):
        return WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title="Test document",
            resource_type=WorkspaceResource.ResourceType.FILE,
            file=approved_fixture_file(SimpleUploadedFile(
                filename,
                b"Test document content",
                content_type="text/plain",
            )),
        )

    def test_new_local_upload_persists_storage_identity(self):
        resource = self.create_resource()

        backend, identity = get_workspace_storage_identity(
            storage=self.storage,
        )

        resource.refresh_from_db()

        self.assertEqual(resource.storage_backend, backend)
        self.assertEqual(resource.storage_identity, identity)
        self.assertEqual(resource.storage_backend, "LOCAL")
        self.assertTrue(self.storage.exists(resource.file.name))

    def test_identity_survives_metadata_update(self):
        resource = self.create_resource()

        original_backend = resource.storage_backend
        original_identity = resource.storage_identity

        resource.title = "Updated title"
        resource.save()
        resource.refresh_from_db()

        self.assertEqual(resource.storage_backend, original_backend)
        self.assertEqual(resource.storage_identity, original_identity)

    def test_link_resource_has_no_storage_identity(self):
        resource = WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title="Documentation",
            resource_type=WorkspaceResource.ResourceType.LINK,
            external_url="https://docs.djangoproject.com/",
        )

        resource.refresh_from_db()

        self.assertEqual(resource.storage_backend, "")
        self.assertEqual(resource.storage_identity, "")

    def test_legacy_file_identity_is_not_guessed(self):
        legacy_name = "projects/123/resources/legacy.txt"

        self.storage.save(
            legacy_name,
            approved_fixture_file(SimpleUploadedFile(
                "legacy.txt",
                b"Existing legacy file content",
                content_type="text/plain",
            )),
        )

        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            resource = WorkspaceResource.objects.create(
                project=self.project,
                uploaded_by=self.owner,
                title="Legacy file",
                resource_type=WorkspaceResource.ResourceType.FILE,
                file=legacy_name,
            )

        resource.refresh_from_db()

        self.assertEqual(resource.storage_backend, "")
        self.assertEqual(resource.storage_identity, "")
        self.assertTrue(self.storage.exists(legacy_name))

    def test_different_local_roots_have_different_identities(self):
        with TemporaryDirectory() as second_directory:
            second_storage = WorkspacePrivateStorage(
                location=second_directory,
            )

            first_backend, first_identity = (
                get_workspace_storage_identity(
                    storage=self.storage,
                )
            )

            second_backend, second_identity = (
                get_workspace_storage_identity(
                    storage=second_storage,
                )
            )

            self.assertEqual(first_backend, second_backend)
            self.assertNotEqual(first_identity, second_identity)