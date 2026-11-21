
"""
DeCode workspace upload ownership lifecycle tests.

Security requirements:

1. An upload whose physical write completed but whose
   resource finalization failed must release its original
   ownership after the finalization attempt has ended.

2. An ambiguous storage failure must retain ACTIVE
   ownership until safe recovery coordination is available.

3. A successfully committed resource must not become
   an uncommitted RELEASED upload.

These tests use isolated local storage and the existing
workspace journal fixture.

No live Appwrite requests are performed.
"""

from unittest.mock import patch

from django.core.exceptions import ValidationError

from workspace.models import WorkspaceResource
from workspace.storage_upload_models import StorageUploadIntent

from workspace.tests.test_resource_upload_journal_contract import (
    WorkspaceUploadJournalContractTests,
)


class WorkspaceUploadOwnershipLifecycleTests(
    WorkspaceUploadJournalContractTests
):

    def test_finalization_failure_releases_owner(self):
        original_save_exact = self.storage.save_exact

        def finish_upload_then_fence_finalization(name, content):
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
            side_effect=finish_upload_then_fence_finalization,
        ):
            with self.assertRaises(ValidationError):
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

        # An already-fenced owner must remain fenced.
        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_finalization_failure_with_active_owner_releases(self):
        original_save_exact = self.storage.save_exact

        def finish_upload_then_block_commit(name, content):
            saved_name = original_save_exact(name, content)

            self.project.status = Project.Status.COMPLETED
            self.project.save(update_fields=["status"])

            return saved_name

        from projects.models import Project

        with patch.object(
            self.storage,
            "save_exact",
            side_effect=finish_upload_then_block_commit,
        ):
            with self.assertRaises(Exception):
                self.upload_resource()

        intent = StorageUploadIntent.objects.get()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.RELEASED,
        )

        self.assertIsNone(intent.resource_id)

    def test_ambiguous_storage_failure_keeps_active_owner(self):
        with patch.object(
            self.storage,
            "save_exact",
            side_effect=OSError("Ambiguous storage failure"),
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

    def test_successful_upload_remains_committed(self):
        resource = self.upload_resource()

        intent = StorageUploadIntent.objects.get(
            resource_id=resource.pk,
        )

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.COMMITTED,
        )

        self.assertNotEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.RELEASED,
        )
