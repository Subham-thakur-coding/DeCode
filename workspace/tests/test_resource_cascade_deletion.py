
"""
Regression tests for workspace resource cascade cleanup.

Covers:
- Project deletion
- Resource queryset deletion
- Direct resource deletion
- Existing authorized deletion service
- Transaction rollback
- Storage failure
- Legacy storage identity
- Mismatched storage identity
"""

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


class WorkspaceResourceCascadeDeletionTests(TestCase):

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        field = WorkspaceResource._meta.get_field("file")

        storage_patcher = patch.object(
            field,
            "storage",
            self.storage,
        )
        storage_patcher.start()
        self.addCleanup(storage_patcher.stop)

        self.owner = User.objects.create_user(
            email="cascade-cleanup-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Cascade Cleanup Project",
            description="Workspace storage lifecycle tests.",
            status=Project.Status.IN_PROGRESS,
        )

    def create_file(self, title="Document"):
        return WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title=title,
            resource_type=WorkspaceResource.ResourceType.FILE,
            file=approved_fixture_file(SimpleUploadedFile(
                "document.txt",
                b"Private cascade test content",
                content_type="text/plain",
            )),
        )

    def create_link(self):
        return WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title="Documentation",
            resource_type=WorkspaceResource.ResourceType.LINK,
            external_url="https://docs.djangoproject.com/",
        )

    def get_task(self, file_name):
        return StorageDeletionTask.objects.get(
            file_name=file_name,
        )

    def assert_completed_cleanup(self, file_name):
        task = self.get_task(file_name)

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
        self.assertFalse(
            self.storage.exists(file_name),
        )

    def test_project_deletion_cleans_file(self):
        resource = self.create_file()
        file_name = resource.file.name
        project_id = self.project.pk

        with self.captureOnCommitCallbacks(execute=True):
            self.project.delete()

        self.assertFalse(
            Project.objects.filter(
                pk=project_id,
            ).exists()
        )
        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

        self.assert_completed_cleanup(file_name)

    def test_project_deletion_cleans_multiple_files(self):
        first = self.create_file("First")
        second = self.create_file("Second")
        self.create_link()

        names = [
            first.file.name,
            second.file.name,
        ]

        with self.captureOnCommitCallbacks(execute=True):
            self.project.delete()

        self.assertEqual(
            StorageDeletionTask.objects.filter(
                file_name__in=names,
            ).count(),
            2,
        )

        for file_name in names:
            self.assert_completed_cleanup(file_name)

    def test_queryset_deletion_cleans_files(self):
        first = self.create_file("First")
        second = self.create_file("Second")

        names = [
            first.file.name,
            second.file.name,
        ]

        with self.captureOnCommitCallbacks(execute=True):
            WorkspaceResource.objects.filter(
                project=self.project,
            ).delete()

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

        for file_name in names:
            self.assert_completed_cleanup(file_name)

    def test_direct_resource_deletion_cleans_file(self):
        resource = self.create_file()
        file_name = resource.file.name

        with self.captureOnCommitCallbacks(execute=True):
            resource.delete()

        self.assert_completed_cleanup(file_name)

    def test_authorized_service_creates_only_one_task(self):
        resource = self.create_file()
        file_name = resource.file.name

        with self.captureOnCommitCallbacks(execute=True):
            delete_project_resource(
                project=self.project,
                user=self.owner,
                resource_id=resource.pk,
            )

        self.assertEqual(
            StorageDeletionTask.objects.filter(
                file_name=file_name,
            ).count(),
            1,
        )

        self.assert_completed_cleanup(file_name)

    def test_project_deletion_rollback_preserves_file(self):
        resource = self.create_file()
        file_name = resource.file.name

        # Django clears an instance's primary key after delete().
        # Keep the original database identifiers before deletion.
        project_id = self.project.pk
        resource_id = resource.pk

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            try:
                with transaction.atomic():
                    self.project.delete()

                    raise RuntimeError(
                        "Simulated project deletion rollback"
                    )

            except RuntimeError:
                pass

        self.assertEqual(len(callbacks), 0)

        self.assertTrue(
            Project.objects.filter(
                pk=project_id,
            ).exists()
        )
        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource_id,
            ).exists()
        )
        self.assertTrue(
            self.storage.exists(file_name),
        )
        self.assertFalse(
            StorageDeletionTask.objects.filter(
                file_name=file_name,
            ).exists()
        )

    def test_storage_failure_preserves_retry_task(self):
        resource = self.create_file()
        file_name = resource.file.name

        with patch.object(
            self.storage,
            "delete",
            side_effect=OSError("Simulated storage outage"),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                self.project.delete()

        task = self.get_task(file_name)

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )
        self.assertEqual(task.attempts, 1)
        self.assertTrue(
            self.storage.exists(file_name),
        )

    def test_legacy_file_is_not_deleted_automatically(self):
        file_name = self.storage.save(
            "projects/legacy/cascade-document.txt",
            approved_fixture_file(SimpleUploadedFile(
                "cascade-document.txt",
                b"Legacy private file",
                content_type="text/plain",
            )),
        )

        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            WorkspaceResource.objects.create(
                project=self.project,
                uploaded_by=self.owner,
                title="Legacy file",
                resource_type=WorkspaceResource.ResourceType.FILE,
                file=file_name,
            )

        with self.captureOnCommitCallbacks(execute=True):
            self.project.delete()

        self.assertTrue(
            self.storage.exists(file_name),
        )
        self.assertFalse(
            StorageDeletionTask.objects.filter(
                file_name=file_name,
            ).exists()
        )

    def test_mismatched_identity_prevents_deletion(self):
        resource = self.create_file()
        file_name = resource.file.name

        # Establish historical ORM identity fixture.
        from unittest.mock import patch as identity_fixture_patch
        with identity_fixture_patch(
            "security.querysets.ProtectedUploadQuerySet._reject_protected_fields",
            return_value=None,
        ):
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).update(
                storage_identity="v1:incorrect-storage-identity",
            )

        with self.captureOnCommitCallbacks(execute=True):
            self.project.delete()

        self.assertTrue(
            self.storage.exists(file_name),
        )
        self.assertFalse(
            StorageDeletionTask.objects.filter(
                file_name=file_name,
            ).exists()
        )
