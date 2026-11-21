
"""
DeCode workspace recovery fencing lifecycle regression tests.

Verify that original upload ownership fencing survives:
- Failed recovery attempts.
- Recovery retries.
- Expired recovery lease reclamation.
- Terminal failure reconciliation.
- Legacy UNKNOWN ownership recovery.

Database-only tests. No physical storage operations.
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
    MAX_RECOVERY_ATTEMPTS,
    claim_specific_upload_recovery,
    fail_upload_recovery,
    reconcile_expired_upload_recoveries,
)


class StorageUploadRecoveryFencingLifecycleTests(
    TransactionTestCase
):

    def make_old_released_upload(self):
        intent, owner_token = register_active_upload(
            storage_backend=(
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            storage_identity="v1:test-storage-identity",
            file_name=(
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
        )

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

    def claim(self, intent):
        result = claim_specific_upload_recovery(
            intent_id=intent.pk,
        )
        self.assertIsNotNone(result)
        return result[1]

    def assert_fenced(self, intent):
        intent.refresh_from_db()
        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.FENCED,
        )

    def test_failed_recovery_preserves_fencing(self):
        intent, owner_token = self.make_old_released_upload()
        lease_token = self.claim(intent)

        self.assertTrue(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=lease_token,
                error_code="TEST_RECOVERY_FAILURE",
            )
        )

        self.assert_fenced(intent)
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )
        self.assertIsNone(intent.lease_token)
        self.assertFalse(
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=owner_token,
            )
        )

    def test_retry_preserves_fencing_and_rotates_lease(self):
        intent, _owner_token = self.make_old_released_upload()
        first_lease = self.claim(intent)

        self.assertTrue(
            fail_upload_recovery(
                intent_id=intent.pk,
                lease_token=first_lease,
                error_code="TEST_RETRY",
            )
        )

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            next_attempt_at=timezone.now() - timedelta(
                minutes=1,
            ),
        )

        second_lease = self.claim(intent)

        self.assertNotEqual(first_lease, second_lease)
        self.assert_fenced(intent)
        self.assertEqual(intent.attempts, 2)

    def test_expired_lease_reclaim_preserves_fencing(self):
        intent, _owner_token = self.make_old_released_upload()
        first_lease = self.claim(intent)

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
        )

        second_lease = self.claim(intent)

        self.assertNotEqual(first_lease, second_lease)
        self.assert_fenced(intent)
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )
        self.assertEqual(intent.attempts, 2)

    def test_terminal_expired_lease_preserves_fencing(self):
        intent, _owner_token = self.make_old_released_upload()
        self.claim(intent)

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(
            attempts=MAX_RECOVERY_ATTEMPTS,
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
        )

        count = reconcile_expired_upload_recoveries()

        self.assertEqual(count, 1)
        self.assert_fenced(intent)
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.FAILED,
        )
        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)

    def test_legacy_unknown_remains_unknown(self):
        old_time = timezone.now() - timedelta(hours=3)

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
                StorageUploadIntent.UploadOwnerState.UNKNOWN
            ),
            next_attempt_at=old_time,
        )

        StorageUploadIntent.objects.filter(
            pk=intent.pk,
        ).update(created_at=old_time)

        self.claim(intent)
        intent.refresh_from_db()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.UNKNOWN,
        )
        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.RECOVERING,
        )
