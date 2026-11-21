
"""
DeCode workspace upload recovery retry contract tests.

Tests:
- Failed recovery is rescheduled with bounded backoff.
- Exhausted recovery attempts become terminal failures.
- Expired final-attempt leases are reconciled.
- Stale tokens cannot modify recovery state.
- Invalid error codes are rejected.

No physical files are accessed or deleted.
"""

import uuid
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent


class StorageUploadRecoveryRetryTests(TransactionTestCase):

    def make_intent(self, *, age_minutes=120, attempts=0):
        intent = StorageUploadIntent.objects.create(
            storage_backend=StorageUploadIntent.StorageBackend.LOCAL,
            storage_identity="v1:test-storage-identity",
            file_name=f"projects/1/resources/{uuid.uuid4().hex}.txt",
            attempts=attempts,
        )

        StorageUploadIntent.objects.filter(pk=intent.pk).update(
            created_at=timezone.now() - timedelta(minutes=age_minutes),
        )

        intent.refresh_from_db()
        return intent

    def test_failed_recovery_is_rescheduled(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
            fail_upload_recovery,
        )

        intent = self.make_intent()

        claimed = claim_specific_upload_recovery(intent_id=intent.pk)
        self.assertIsNotNone(claimed)

        _, token = claimed
        before_failure = timezone.now()

        self.assertTrue(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=token,
                error_code="STORAGE_UNAVAILABLE",
            )
        )

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )
        self.assertEqual(intent.attempts, 1)
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)
        self.assertEqual(
            intent.last_error_code,
            "STORAGE_UNAVAILABLE",
        )
        self.assertGreaterEqual(
            intent.next_attempt_at,
            before_failure + timedelta(minutes=1),
        )

    def test_retry_not_claimable_before_due_time(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
            fail_upload_recovery,
        )

        intent = self.make_intent()
        _, token = claim_specific_upload_recovery(intent_id=intent.pk)

        fail_upload_recovery(
            intent_id=intent.pk,
            lease_token=token,
            error_code="STORAGE_UNAVAILABLE",
        )

        self.assertIsNone(
            claim_specific_upload_recovery(intent_id=intent.pk)
        )

    def test_tenth_failed_attempt_becomes_terminal(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
            fail_upload_recovery,
        )

        intent = self.make_intent(attempts=9)
        claimed = claim_specific_upload_recovery(intent_id=intent.pk)

        self.assertIsNotNone(claimed)
        _, token = claimed

        self.assertTrue(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=token,
                error_code="STORAGE_UNAVAILABLE",
            )
        )

        intent.refresh_from_db()

        self.assertEqual(intent.attempts, 10)
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.FAILED,
        )
        self.assertIsNone(
            claim_specific_upload_recovery(intent_id=intent.pk)
        )

    def test_expired_final_attempt_is_reconciled(self):
        from workspace.services.storage_upload_recovery import (
            reconcile_expired_upload_recoveries,
        )

        intent = self.make_intent(attempts=10)

        StorageUploadIntent.objects.filter(pk=intent.pk).update(
            status=StorageUploadIntent.Status.RECOVERING,
            lease_token=uuid.uuid4(),
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )

        reconciled = reconcile_expired_upload_recoveries()

        self.assertEqual(reconciled, 1)

        intent.refresh_from_db()

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.FAILED,
        )
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)
        self.assertEqual(
            intent.last_error_code,
            "LEASE_EXPIRED_MAX_ATTEMPTS",
        )

    def test_stale_token_cannot_fail_recovery(self):
        from workspace.services.storage_upload_recovery import (
            claim_specific_upload_recovery,
            fail_upload_recovery,
        )

        intent = self.make_intent()
        claimed = claim_specific_upload_recovery(intent_id=intent.pk)
        self.assertIsNotNone(claimed)

        self.assertFalse(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=uuid.uuid4(),
                error_code="STORAGE_UNAVAILABLE",
            )
        )

        intent.refresh_from_db()
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )

    def test_invalid_error_code_is_rejected(self):
        from workspace.services.storage_upload_recovery import (
            fail_upload_recovery,
        )

        intent = self.make_intent()

        with self.assertRaises(ValueError):
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=uuid.uuid4(),
                error_code="secret: invalid message",
            )
