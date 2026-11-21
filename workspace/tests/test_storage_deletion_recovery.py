
"""
Regression tests for interrupted storage deletion workers.

No physical files are deleted.
No Appwrite requests are performed.
"""

import uuid
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from workspace.services.storage_deletion import (
    MAX_ATTEMPTS,
    claim_next_deletion_task,
)
from workspace.storage_deletion_models import StorageDeletionTask


class StorageDeletionRecoveryTests(TestCase):

    def test_expired_final_attempt_becomes_failed(self):
        """
        An interrupted worker must not leave an exhausted
        task permanently stuck in PROCESSING.
        """
        task = StorageDeletionTask.objects.create(
            storage_backend=StorageDeletionTask.StorageBackend.LOCAL,
            storage_identity="isolated-recovery-test",
            file_name=f"projects/tests/{uuid.uuid4().hex}.txt",
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=MAX_ATTEMPTS,
            lease_token=uuid.uuid4(),
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
            next_attempt_at=(
                timezone.now() - timedelta(minutes=5)
            ),
        )

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )
        self.assertIsNone(task.lease_token)
        self.assertIsNone(task.lease_expires_at)
        self.assertEqual(
            task.last_error_code,
            "LEASE_EXPIRED_MAX_ATTEMPTS",
        )

    def test_expired_final_attempt_cannot_be_reclaimed(self):
        """
        Exhausted tasks must never receive an eleventh
        deletion attempt.
        """
        task = StorageDeletionTask.objects.create(
            storage_backend=StorageDeletionTask.StorageBackend.LOCAL,
            storage_identity="isolated-recovery-test",
            file_name=f"projects/tests/{uuid.uuid4().hex}.txt",
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=MAX_ATTEMPTS,
            lease_token=uuid.uuid4(),
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
            next_attempt_at=timezone.now(),
        )

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()

        self.assertEqual(task.attempts, MAX_ATTEMPTS)
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )
