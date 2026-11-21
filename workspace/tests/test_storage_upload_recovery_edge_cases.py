
"""
DeCode workspace upload recovery edge-case security tests.

Focus:
- Protect resource-linked intents from recovery.
- Reject completion with expired leases.
- Reject failure updates with expired leases.
- Prevent recovery of terminal states.
- Ensure retry delays are bounded.

These tests perform no physical storage operations.
"""

import uuid
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone

from workspace.services.storage_upload_recovery import (
    calculate_recovery_retry_delay,
    claim_specific_upload_recovery,
    complete_upload_recovery,
    fail_upload_recovery,
    reconcile_expired_upload_recoveries,
)
from workspace.storage_upload_models import StorageUploadIntent


class StorageUploadRecoveryEdgeCaseTests(TransactionTestCase):

    def make_intent(
        self,
        *,
        status=StorageUploadIntent.Status.REGISTERED,
        attempts=0,
        resource_id=None,
        lease_token=None,
        lease_expires_at=None,
    ):
        intent = StorageUploadIntent.objects.create(
            storage_backend=StorageUploadIntent.StorageBackend.LOCAL,
            storage_identity="v1:test-storage-identity",
            file_name=(
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
            status=status,
            attempts=attempts,
            resource_id=resource_id,
            lease_token=lease_token,
            lease_expires_at=lease_expires_at,
        )

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            created_at=timezone.now() - timedelta(hours=2),
        )

        intent.refresh_from_db()
        return intent

    def test_resource_linked_registered_intent_cannot_be_claimed(self):
        intent = self.make_intent(resource_id=42)

        self.assertIsNone(
            claim_specific_upload_recovery(intent_id=intent.pk)
        )

        intent.refresh_from_db()
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

    def test_resource_linked_expired_lease_is_not_reconciled(self):
        token = uuid.uuid4()

        intent = self.make_intent(
            status=StorageUploadIntent.Status.RECOVERING,
            attempts=10,
            resource_id=42,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )

        reconciled = reconcile_expired_upload_recoveries()

        self.assertEqual(reconciled, 0)

        intent.refresh_from_db()
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )
        self.assertEqual(intent.lease_token, token)

    def test_expired_lease_cannot_complete_recovery(self):
        token = uuid.uuid4()

        intent = self.make_intent(
            status=StorageUploadIntent.Status.RECOVERING,
            attempts=1,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(seconds=30),
        )

        self.assertFalse(
            complete_upload_recovery(
                intent_id=intent.pk,
                lease_token=token,
            )
        )

        intent.refresh_from_db()
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )

    def test_expired_lease_cannot_record_failure(self):
        token = uuid.uuid4()

        intent = self.make_intent(
            status=StorageUploadIntent.Status.RECOVERING,
            attempts=1,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(seconds=30),
        )

        self.assertFalse(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=token,
                error_code="STORAGE_UNAVAILABLE",
            )
        )

        intent.refresh_from_db()
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )

    def test_terminal_intents_cannot_be_claimed(self):
        for status in (
            StorageUploadIntent.Status.COMMITTED,
            StorageUploadIntent.Status.RECOVERED,
            StorageUploadIntent.Status.FAILED,
        ):
            with self.subTest(status=status):
                intent = self.make_intent(status=status)

                self.assertIsNone(
                    claim_specific_upload_recovery(
                        intent_id=intent.pk,
                    )
                )

    def test_retry_delay_is_bounded(self):
        self.assertEqual(
            calculate_recovery_retry_delay(1),
            timedelta(minutes=1),
        )
        self.assertEqual(
            calculate_recovery_retry_delay(2),
            timedelta(minutes=2),
        )
        self.assertEqual(
            calculate_recovery_retry_delay(3),
            timedelta(minutes=4),
        )
        self.assertLessEqual(
            calculate_recovery_retry_delay(100),
            timedelta(hours=24),
        )
