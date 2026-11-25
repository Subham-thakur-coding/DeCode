
"""
Contract tests for durable workspace upload journaling.

A workspace upload must:
- Register a durable upload intent before physical storage.
- Preserve the exact registered filename.
- Associate the committed resource with its upload intent.
- Reject uploads inside an existing database transaction.
- Preserve a recoverable journal entry when physical upload fails.

These tests use isolated local filesystem storage.

No live Appwrite requests are performed.
"""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase

from projects.models import Project
from workspace.models import WorkspaceResource
from workspace.services.resources import create_file_resource
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_upload_models import StorageUploadIntent


User = get_user_model()


class WorkspaceUploadJournalContractTests(TransactionTestCase):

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
            email="journal-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Durable Upload Journal",
            description="Upload journal contract tests.",
            status=Project.Status.IN_PROGRESS,
        )

        from unittest.mock import patch as scanner_patch
        from security.tests.approved_uploads import make_approved_upload

        controlled_security_scanner = scanner_patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_approved_upload,
        )

        controlled_security_scanner.start()
        self.addCleanup(controlled_security_scanner.stop)

    @staticmethod
    def make_upload():
        return SimpleUploadedFile(
            "journal-test.txt",
            b"Durable workspace upload test.",
            content_type="text/plain",
        )

    def upload_resource(self):
        return create_file_resource(
            project=self.project,
            user=self.owner,
            title="Journal Test Document",
            uploaded_file=self.make_upload(),
        )

    def test_successful_upload_creates_committed_intent(self):
        resource = self.upload_resource()

        intent = StorageUploadIntent.objects.get(
            resource_id=resource.pk,
        )

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.COMMITTED,
        )

        self.assertEqual(
            intent.file_name,
            resource.file.name,
        )

        self.assertEqual(
            intent.storage_backend,
            resource.storage_backend,
        )

        self.assertEqual(
            intent.storage_identity,
            resource.storage_identity,
        )

    def test_intent_exists_before_physical_upload(self):
        observed = []

        original_save_exact = self.storage.save_exact

        def verify_intent_before_upload(name, content):
            intent = StorageUploadIntent.objects.get(
                file_name=name,
            )

            observed.append(intent.status)

            self.assertEqual(
                intent.status,
                StorageUploadIntent.Status.REGISTERED,
            )

            return original_save_exact(
                name,
                content,
            )

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=verify_intent_before_upload,
        ):
            self.upload_resource()

        self.assertEqual(
            observed,
            [StorageUploadIntent.Status.REGISTERED],
        )

    def test_successful_upload_preserves_registered_filename(self):
        resource = self.upload_resource()

        intent = StorageUploadIntent.objects.get(
            resource_id=resource.pk,
        )

        self.assertEqual(
            resource.file.name,
            intent.file_name,
        )

        self.assertTrue(
            self.storage.exists(intent.file_name)
        )

    def test_failed_physical_upload_keeps_recoverable_intent(self):
        with patch.object(
            self.storage,
            "save_exact",
            side_effect=OSError(
                "Simulated storage failure"
            ),
        ):
            with self.assertRaises(OSError):
                self.upload_resource()

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

        intents = StorageUploadIntent.objects.all()

        self.assertEqual(
            intents.count(),
            1,
        )

        intent = intents.get()

        self.assertIn(
            intent.status,
            [
                StorageUploadIntent.Status.REGISTERED,
                StorageUploadIntent.Status.FAILED,
            ],
        )

        self.assertIsNone(intent.resource_id)

    def test_outer_transaction_rejected_without_intent(self):
        with transaction.atomic():
            with self.assertRaises(ValidationError):
                self.upload_resource()

        self.assertFalse(
            StorageUploadIntent.objects.exists()
        )

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

    def test_successful_upload_does_not_use_ordinary_save(self):
        with patch.object(
            self.storage,
            "save",
            side_effect=AssertionError(
                "Journal uploads must not use Storage.save()."
            ),
        ):
            resource = self.upload_resource()

        self.assertTrue(
            self.storage.exists(resource.file.name)
        )

    def test_successful_upload_creates_one_intent(self):
        self.upload_resource()

        self.assertEqual(
            StorageUploadIntent.objects.count(),
            1,
        )

        self.assertEqual(
            StorageUploadIntent.objects.filter(
                status=StorageUploadIntent.Status.COMMITTED,
            ).count(),
            1,
        )
