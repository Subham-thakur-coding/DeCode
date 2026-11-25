from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TestCase

from projects.models import Project
from workspace.models import WorkspaceResource
from workspace.services.resources import delete_project_resource
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_deletion_models import StorageDeletionTask

from security.tests.approved_uploads import approved_fixture_file


User = get_user_model()


class ResourceDurableDeletionTests(TestCase):

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        field = WorkspaceResource._meta.get_field("file")
        patcher = patch.object(field, "storage", self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.owner = User.objects.create_user(
            email="durable-delete-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Durable Deletion Project",
            description="Testing storage cleanup transactions.",
            status=Project.Status.IN_PROGRESS,
        )

    def create_file_resource(self):
        return WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title="Document",
            resource_type=WorkspaceResource.ResourceType.FILE,
            file=approved_fixture_file(SimpleUploadedFile(
                "document.txt",
                b"Private workspace content",
                content_type="text/plain",
            )),
        )

    def delete_resource(self, resource):
        delete_project_resource(
            project=self.project,
            user=self.owner,
            resource_id=resource.pk,
        )

    def test_successful_deletion_completes_durable_task(self):
        resource = self.create_file_resource()
        stored_name = resource.file.name

        with self.captureOnCommitCallbacks(execute=True):
            self.delete_resource(resource)

        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

        task = StorageDeletionTask.objects.get(
            file_name=stored_name,
        )

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
        self.assertFalse(self.storage.exists(stored_name))

    def test_outer_transaction_rollback_preserves_resource(self):
        resource = self.create_file_resource()
        stored_name = resource.file.name

        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    self.delete_resource(resource)
                    raise RuntimeError("Simulated rollback")
            except RuntimeError:
                pass

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )
        self.assertFalse(
            StorageDeletionTask.objects.filter(
                file_name=stored_name,
            ).exists()
        )
        self.assertTrue(self.storage.exists(stored_name))

    def test_storage_failure_leaves_pending_task(self):
        resource = self.create_file_resource()
        stored_name = resource.file.name

        with patch.object(
            self.storage,
            "delete",
            side_effect=OSError("Simulated storage outage"),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                self.delete_resource(resource)

        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

        task = StorageDeletionTask.objects.get(
            file_name=stored_name,
        )

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )
        self.assertTrue(self.storage.exists(stored_name))