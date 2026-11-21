
"""
DeCode active upload recovery exclusion tests.

Security contract:
An upload with ACTIVE ownership must never be claimed
for recovery solely because its registration is old.

These tests operate only on database records.
They do not access or delete physical storage.
"""

import uuid
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent
from workspace.services.storage_upload_recovery import (
    claim_next_upload_recovery,
    claim_specific_upload_recovery,
)


class ActiveUploadRecoveryExclusionTests(TransactionTestCase):

    def make_old_active_intent(self):
        intent = StorageUploadIntent.objects.create(
            storage_backend=(
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            storage_identity="v1:test-storage-identity",
            file_name=(
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
            status=StorageUploadIntent.Status.REGISTERED,
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            ),
            upload_owner_token=uuid.uuid4(),
            next_attempt_at=(
                timezone.now() - timedelta(hours=3)
            ),
        )

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            created_at=(
                timezone.now() - timedelta(hours=3)
            ),
        )

        intent.refresh_from_db()
        return intent

    def test_specific_claim_rejects_active_upload(self):
        intent = self.make_old_active_intent()

        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNone(result)

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertEqual(intent.attempts, 0)
        self.assertIsNone(intent.lease_token)

    def test_next_claim_skips_active_upload(self):
        intent = self.make_old_active_intent()

        result = claim_next_upload_recovery()

        self.assertIsNone(result)

        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

    def test_active_upload_remains_unclaimed_after_repeated_checks(self):
        intent = self.make_old_active_intent()

        for _ in range(3):
            self.assertIsNone(
                claim_specific_upload_recovery(
                    intent_id=intent.pk,
                )
            )

        intent.refresh_from_db()

        self.assertEqual(intent.attempts, 0)
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)
