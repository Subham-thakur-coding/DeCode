
"""
DeCode durable upload recovery ownership contract tests.

These tests establish the database-side safety rules for
claiming abandoned workspace upload intents.

A recovery claim must:
- Never claim a newly registered active upload.
- Never claim a committed upload.
- Claim an eligible abandoned upload exclusively.
- Reject a second worker while the recovery lease is active.
- Allow reclaiming an expired recovery lease.
- Reject stale or incorrect completion tokens.

These tests do not perform physical storage operations.

IMPORTANT:
A database lease alone does not prove that an external
upload has stopped. Physical cleanup requires additional
coordination and safety verification.
"""

import uuid
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent


class StorageUploadRecoveryClaimTests(TransactionTestCase):

    def make_intent(
        self,
        *,
        status=StorageUploadIntent.Status.REGISTERED,
        age_minutes=0,
        next_attempt_at=None,
        lease_expires_at=None,
        lease_token=None,
    ):
        intent = StorageUploadIntent.objects.create(
            storage_backend=(
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            storage_identity="v1:test-storage-identity",
            file_name=(
                "projects/1/resources/"
                f"{uuid.uuid4().hex}.txt"
            ),
            status=status,
            next_attempt_at=(
                next_attempt_at
                if next_attempt_at is not None
                else timezone.now()
            ),
            lease_expires_at=lease_expires_at,
            lease_token=lease_token,
        )

        if age_minutes:
            created_at = (
                timezone.now()
                - timedelta(minutes=age_minutes)
            )

            StorageUploadIntent.objects.filter(
                pk=intent.pk,
            ).update(
                created_at=created_at,
            )

            intent.refresh_from_db()

        return intent

    def test_newly_registered_upload_cannot_be_claimed(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
        )

        intent = self.make_intent()

        claimed = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNone(claimed)

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

    def test_committed_upload_cannot_be_claimed(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
        )

        intent = self.make_intent(
            status=StorageUploadIntent.Status.COMMITTED,
            age_minutes=120,
        )

        claimed = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNone(claimed)

    def test_old_registered_upload_can_be_claimed(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
        )

        intent = self.make_intent(
            age_minutes=120,
        )

        claimed = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(claimed)

        task, token = claimed

        self.assertEqual(task.pk, intent.pk)
        self.assertIsNotNone(token)

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )

        self.assertEqual(
            intent.lease_token,
            token,
        )

        self.assertEqual(intent.attempts, 1)

    def test_second_worker_cannot_claim_active_recovery_lease(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
        )

        intent = self.make_intent(
            age_minutes=120,
        )

        first = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(first)

        second = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNone(second)

    def test_expired_recovery_lease_can_be_reclaimed(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
        )

        old_token = uuid.uuid4()

        intent = self.make_intent(
            status=StorageUploadIntent.Status.RECOVERING,
            age_minutes=120,
            lease_token=old_token,
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
        )

        intent.attempts = 1
        intent.save(update_fields=["attempts"])

        claimed = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(claimed)

        _, new_token = claimed

        self.assertNotEqual(new_token, old_token)

        intent.refresh_from_db()

        self.assertEqual(intent.attempts, 2)
        self.assertEqual(intent.lease_token, new_token)

    def test_stale_token_cannot_complete_recovery(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
            complete_upload_recovery,
        )

        intent = self.make_intent(
            age_minutes=120,
        )

        claimed = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )

        self.assertIsNotNone(claimed)

        _, valid_token = claimed

        stale_token = uuid.uuid4()

        completed = complete_upload_recovery(
            intent_id=intent.pk,
            lease_token=stale_token,
        )

        self.assertFalse(completed)

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )

        self.assertEqual(
            intent.lease_token,
            valid_token,
        )
