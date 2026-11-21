
"""
DeCode workspace upload finalization fencing tests.

A workspace resource must not be committed when its
durable upload intent has lost original upload ownership.

The final resource creation and upload journal transition
must remain atomic.

These tests use isolated local storage and the existing
workspace journal test fixtures.

No live Appwrite requests are performed.
"""

import uuid
from unittest.mock import patch

from workspace.models import WorkspaceResource
from workspace.storage_upload_models import StorageUploadIntent

from workspace.tests.test_resource_upload_journal_contract import (
    WorkspaceUploadJournalContractTests,
)


class WorkspaceUploadFinalizationFencingTests(
    WorkspaceUploadJournalContractTests
):
    """
    Extend existing workspace journal fixtures.

    Inherited tests provide additional regression coverage.
    """

    def test_wrong_owner_token_prevents_resource_commit(self):
        original_save_exact = self.storage.save_exact

        def replace_owner_token(name, content):
            saved_name = original_save_exact(name, content)

            StorageUploadIntent.objects.filter(
                file_name=name,
            ).update(
                upload_owner_token=uuid.uuid4(),
            )

            return saved_name

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=replace_owner_token,
        ):
            with self.assertRaises(Exception):
                self.upload_resource()

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertIsNone(intent.resource_id)

    def test_fenced_owner_cannot_finalize_resource(self):
        original_save_exact = self.storage.save_exact

        def fence_owner(name, content):
            saved_name = original_save_exact(name, content)

            StorageUploadIntent.objects.filter(
                file_name=name,
            ).update(
                upload_owner_state=(
                    StorageUploadIntent.UploadOwnerState.FENCED
                ),
            )

            return saved_name

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=fence_owner,
        ):
            with self.assertRaises(Exception):
                self.upload_resource()

        self.assertFalse(
            WorkspaceResource.objects.filter(
                project=self.project,
            ).exists()
        )

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertIsNone(intent.resource_id)

    def test_valid_owner_finalizes_resource(self):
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

        self.assertIsInstance(
            intent.upload_owner_token,
            uuid.UUID,
        )

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )
