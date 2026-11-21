
"""
DeCode workspace upload recovery fencing contract tests.

Purpose:
Verify that recovery ownership is coordinated with original
upload ownership.

Security requirements:
- ACTIVE uploads cannot be claimed because of age.
- RELEASED uploads can be claimed when otherwise eligible.
- Claiming a RELEASED upload must atomically fence its
  original upload ownership.
- An old owner cannot release a fenced upload.
- Recovery completion must preserve fencing.
- Recovery leases do not authorize physical deletion.

These tests use database records only.
No local files or Appwrite objects are accessed.
"""

import uuid
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent
from workspace.services.storage_upload_ownership import (
    register_active_upload,
    release_upload_ownership,
)
from workspace.services.storage_upload_recovery import (
    claim_next_upload_recovery,
    claim_specific_upload_recovery,
    complete_upload_recovery,
)


class StorageUploadRecoveryFencingTests(TransactionTestCase):

    def make_old_upload(self, *, released=False):
        intent, owner_token = register_active_upload(
            storage_backend=(
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            storage_identity="v1:test-storage-identity",
            file_name=(
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
        )

        if released:
            self.assertTrue(
                release_upload_ownership(
                    intent_id=intent.pk,
                    owner_token=owner_token,
                )
            )

        old_time = timezone.now() - timedelta(hours=3)

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            created_at=old_time,
            next_attempt_at=old_time,
        )

        intent.refresh_from_db()

        return intent, owner_token

    def test_active_upload_cannot_be_claimed(self):
        intent, _owner_token = self.make_old_upload()

        self.assertIsNone(
            claim_specific_upload_recovery(
                intent_id=intent.pk,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )
        self.assertEqual(intent.attempts, 0)

    def test_released_upload_can_be_claimed(self):
        intent, _owner_token = self.make_old_upload(
            released=True,
        )

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(result)

        _claimed_intent, lease_token = result

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )
        self.assertEqual(
            intent.lease_token,
            lease_token,
        )
        self.assertEqual(intent.attempts, 1)

    def test_specific_claim_fences_released_owner(self):
        intent, _owner_token = self.make_old_upload(
            released=True,
        )

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(result)

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_next_claim_fences_released_owner(self):
        intent, _owner_token = self.make_old_upload(
            released=True,
        )

        result = claim_next_upload_recovery()

        self.assertIsNotNone(result)

        claimed_intent, _lease_token = result

        self.assertEqual(
            claimed_intent.pk,
            intent.pk,
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_original_owner_cannot_release_after_claim(self):
        intent, owner_token = self.make_old_upload(
            released=True,
        )

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(result)

        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=owner_token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_recovery_completion_preserves_fencing(self):
        intent, _owner_token = self.make_old_upload(
            released=True,
        )

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(result)

        _claimed_intent, lease_token = result

        self.assertTrue(
            complete_upload_recovery(
                intent_id=intent.pk,
                lease_token=lease_token,
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERED,
        )
        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)

    def test_claim_does_not_change_storage_identity(self):
        intent, _owner_token = self.make_old_upload(
            released=True,
        )

        original_backend = intent.storage_backend
        original_identity = intent.storage_identity
        original_file_name = intent.file_name

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(result)

        intent.refresh_from_db()

        self.assertEqual(
            intent.storage_backend,
            original_backend,
        )
        self.assertEqual(
            intent.storage_identity,
            original_identity,
        )
        self.assertEqual(
            intent.file_name,
            original_file_name,
        )
