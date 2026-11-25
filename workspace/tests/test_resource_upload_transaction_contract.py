
"""
DeCode workspace upload transaction contract tests.

These tests establish the intended transaction safety contract
for workspace file uploads.

An upload must not begin inside an existing database
transaction because its durable upload intent must be
committed independently before physical storage begins.

These tests are intentionally written before implementing
the production transaction guard.

Expected initial result:
- Normal upload passes.
- Nested transaction rejection tests fail until the guard
  is implemented.

Use TransactionTestCase to avoid Django TestCase's
automatic enclosing transaction.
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

from security.tests.approved_uploads import make_approved_upload


User = get_user_model()


class WorkspaceUploadTransactionContractTests(TransactionTestCase):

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
            email="upload-transaction-owner@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Upload Transaction Contract",
            description="Workspace upload transaction safety tests.",
            status=Project.Status.IN_PROGRESS,
        )

        controlled_security_scanner = patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_approved_upload,
        )
        controlled_security_scanner.start()
        self.addCleanup(controlled_security_scanner.stop)

    @staticmethod
    def make_upload():
        return SimpleUploadedFile(
            "transaction-test.txt",
            b"Private workspace transaction test.",
            content_type="text/plain",
        )

    def upload_resource(self):
        return create_file_resource(
            project=self.project,
            user=self.owner,
            title="Transaction Test Document",
            uploaded_file=self.make_upload(),
        )

    def assert_no_resources(self):
        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

    def assert_no_physical_files(self):
        from pathlib import Path

        files = [
            path
            for path in Path(
                self.temp_directory.name
            ).rglob("*")
            if path.is_file()
        ]

        self.assertEqual(
            files,
            [],
        )

    def test_normal_upload_outside_transaction_succeeds(self):
        self.assertFalse(
            transaction.get_connection().in_atomic_block
        )

        resource = self.upload_resource()

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

        self.assertTrue(
            self.storage.exists(
                resource.file.name,
            )
        )

    def test_upload_inside_outer_transaction_is_rejected(self):
        with transaction.atomic():
            with self.assertRaises(ValidationError):
                self.upload_resource()

            self.assert_no_resources()

        self.assert_no_physical_files()

    def test_upload_inside_nested_transaction_is_rejected(self):
        with transaction.atomic():
            with transaction.atomic():
                with self.assertRaises(ValidationError):
                    self.upload_resource()

                self.assert_no_resources()

        self.assert_no_physical_files()

    def test_rejected_upload_does_not_create_resource(self):
        with transaction.atomic():
            with self.assertRaises(ValidationError):
                self.upload_resource()

        self.assert_no_resources()

    def test_rejected_upload_does_not_write_storage(self):
        with patch.object(
            self.storage,
            "save",
            wraps=self.storage.save,
        ) as storage_save:
            with transaction.atomic():
                with self.assertRaises(ValidationError):
                    self.upload_resource()

            storage_save.assert_not_called()

        self.assert_no_physical_files()
