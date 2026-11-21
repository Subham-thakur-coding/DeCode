
"""
DeCode workspace active-upload integration tests.

Verifies that the real workspace resource creation service
registers durable ACTIVE ownership before physical upload.

Uses the existing journal test fixtures and isolated local
storage. No live Appwrite requests are performed.

Initial expected result:
RED until create_file_resource integrates active ownership.
"""

import uuid
from unittest.mock import patch

from workspace.storage_upload_models import StorageUploadIntent

from workspace.tests.test_resource_upload_journal_contract import (
    WorkspaceUploadJournalContractTests,
)


class WorkspaceActiveUploadIntegrationTests(
    WorkspaceUploadJournalContractTests
):
    """
    Extend the existing durable journal test fixture.

    Inherited journal tests also run, providing regression
    coverage for the original upload contract.
    """

    def test_intent_is_active_before_physical_upload(self):
        observed = []

        original_save_exact = self.storage.save_exact

        def inspect_upload(name, content):
            intent = StorageUploadIntent.objects.get(
                file_name=name,
            )

            observed.append(
                (
                    intent.status,
                    intent.upload_owner_state,
                    intent.upload_owner_token,
                    intent.lease_token,
                )
            )

            return original_save_exact(name, content)

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=inspect_upload,
        ):
            self.upload_resource()

        self.assertEqual(len(observed), 1)

        (
            status,
            owner_state,
            owner_token,
            recovery_token,
        ) = observed[0]

        self.assertEqual(
            status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertEqual(
            owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertIsInstance(owner_token, uuid.UUID)

        self.assertIsNone(recovery_token)

    def test_committed_resource_preserves_upload_owner(self):
        resource = self.upload_resource()

        intent = StorageUploadIntent.objects.get(
            resource_id=resource.pk,
        )

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.COMMITTED,
        )

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertIsInstance(
            intent.upload_owner_token,
            uuid.UUID,
        )

        self.assertEqual(
            intent.file_name,
            resource.file.name,
        )

    def test_failed_upload_retains_active_owner_record(self):
        with patch.object(
            self.storage,
            "save_exact",
            side_effect=OSError(
                "Simulated interrupted upload"
            ),
        ):
            with self.assertRaises(OSError):
                self.upload_resource()

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertIsInstance(
            intent.upload_owner_token,
            uuid.UUID,
        )

        self.assertIsNone(intent.resource_id)
