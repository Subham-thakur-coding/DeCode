
"""
DeCode workspace upload ownership release contract tests.

A registered upload owner may explicitly release ownership
only while retaining the correct ownership token.

Release does not authorize physical deletion. It only
records that the original upload owner has relinquished
its active claim.

No physical storage operations are performed.
"""

import uuid

from django.test import TransactionTestCase

from workspace.storage_upload_models import StorageUploadIntent
from workspace.services.storage_upload_ownership import (
    register_active_upload,
    release_upload_ownership,
)


class StorageUploadOwnerReleaseTests(TransactionTestCase):

    def make_upload(self):
        return register_active_upload(
            storage_backend=(
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            storage_identity="v1:test-storage-identity",
            file_name=(
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
        )

    def test_valid_owner_can_release_registered_upload(self):
        intent, token = self.make_upload()

        self.assertTrue(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.RELEASED,
        )
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )
        self.assertEqual(intent.upload_owner_token, token)
        self.assertIsNone(intent.resource_id)

    def test_wrong_token_cannot_release_upload(self):
        intent, _token = self.make_upload()

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=uuid.uuid4(),
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

    def test_invalid_token_type_is_rejected(self):
        intent, _token = self.make_upload()

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token="not-a-uuid",
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

    def test_fenced_owner_cannot_release_upload(self):
        intent, token = self.make_upload()

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.FENCED
            ),
        )

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_committed_upload_cannot_be_released(self):
        intent, token = self.make_upload()

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            status=StorageUploadIntent.Status.COMMITTED,
            resource_id=12345,
        )

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

    def test_recovery_leased_upload_cannot_be_released(self):
        intent, token = self.make_upload()

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            lease_token=uuid.uuid4(),
        )

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

    def test_release_is_not_repeatable(self):
        intent, token = self.make_upload()

        self.assertTrue(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

    def test_release_does_not_change_recovery_status(self):
        intent, token = self.make_upload()

        self.assertTrue(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )
        self.assertEqual(intent.attempts, 0)
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)
        self.assertIsNone(intent.completed_at)
