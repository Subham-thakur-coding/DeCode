
"""
DeCode durable workspace upload failure-safety tests.

Verifies:
1. A database failure after physical upload leaves a
   durable, recoverable upload intent.
2. An existing committed resource is preserved when
   a subsequent upload fails.
3. A failed resource transaction does not incorrectly
   mark its upload intent as COMMITTED.

No live Appwrite requests are performed.
"""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase

from projects.models import Project
from workspace.models import WorkspaceResource
from workspace.services.resources import create_file_resource
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_upload_models import StorageUploadIntent

from security.tests.approved_uploads import make_approved_upload


User = get_user_model()


class WorkspaceUploadFailureSafetyTests(TransactionTestCase):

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
            email="upload-failure-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Upload Failure Safety",
            description="Journal recovery safety tests.",
            status=Project.Status.IN_PROGRESS,
        )

        controlled_security_scanner = patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_approved_upload,
        )
        controlled_security_scanner.start()
        self.addCleanup(controlled_security_scanner.stop)

    @staticmethod
    def make_upload(filename="failure-test.txt"):
        return SimpleUploadedFile(
            filename,
            b"Private workspace failure safety test.",
            content_type="text/plain",
        )

    def upload_resource(self, filename="failure-test.txt"):
        return create_file_resource(
            project=self.project,
            user=self.owner,
            title="Failure Safety Document",
            uploaded_file=self.make_upload(filename),
        )

    def test_database_failure_preserves_recoverable_intent(self):
        """
        A physical file may exist after a resource database
        failure. Its durable intent must survive rollback.
        """

        original_save_exact = self.storage.save_exact
        uploaded_names = []

        def capture_physical_upload(name, content):
            result = original_save_exact(name, content)
            uploaded_names.append(result)
            return result

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=capture_physical_upload,
        ):
            with patch.object(
                WorkspaceResource,
                "save",
                side_effect=RuntimeError(
                    "Simulated resource database failure"
                ),
            ):
                with self.assertRaises(RuntimeError):
                    self.upload_resource()

        self.assertEqual(len(uploaded_names), 1)

        self.assertTrue(
            self.storage.exists(uploaded_names[0])
        )

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

        self.assertEqual(
            StorageUploadIntent.objects.count(),
            1,
        )

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertIsNone(intent.resource_id)

        self.assertEqual(
            intent.file_name,
            uploaded_names[0],
        )

    def test_failed_upload_preserves_existing_committed_resource(self):
        """
        A subsequent failed upload must not affect a
        previously committed workspace resource.
        """

        existing = self.upload_resource(
            "existing-resource.txt"
        )

        existing_name = existing.file.name
        existing_content = self.storage.open(
            existing_name,
            "rb",
        ).read()

        with patch.object(
            WorkspaceResource,
            "save",
            side_effect=RuntimeError(
                "Simulated second resource failure"
            ),
        ):
            with self.assertRaises(RuntimeError):
                self.upload_resource(
                    "second-resource.txt"
                )

        existing.refresh_from_db()

        self.assertEqual(
            existing.file.name,
            existing_name,
        )

        self.assertTrue(
            self.storage.exists(existing_name)
        )

        with self.storage.open(
            existing_name,
            "rb",
        ) as handle:
            self.assertEqual(
                handle.read(),
                existing_content,
            )

        committed = StorageUploadIntent.objects.get(
            resource_id=existing.pk,
        )

        self.assertEqual(
            committed.status,
            StorageUploadIntent.Status.COMMITTED,
        )

        self.assertEqual(
            StorageUploadIntent.objects.filter(
                status=StorageUploadIntent.Status.REGISTERED,
            ).count(),
            1,
        )

    def test_failed_resource_transaction_never_commits_intent(self):
        """
        Resource persistence and intent completion must
        succeed or roll back together.
        """

        with patch.object(
            WorkspaceResource,
            "save",
            side_effect=RuntimeError(
                "Simulated transaction failure"
            ),
        ):
            with self.assertRaises(RuntimeError):
                self.upload_resource()

        self.assertEqual(
            StorageUploadIntent.objects.count(),
            1,
        )

        self.assertFalse(
            StorageUploadIntent.objects.filter(
                status=StorageUploadIntent.Status.COMMITTED,
            ).exists()
        )

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertIsNone(intent.resource_id)

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )
