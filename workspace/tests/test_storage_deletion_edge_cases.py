
"""
Edge-case tests for durable storage deletion tasks.

All tests use Django's isolated test database.
No real filesystem or Appwrite deletion occurs.
"""

import uuid
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from workspace.services.storage_deletion import (
    MAX_ATTEMPTS,
    calculate_retry_delay,
    claim_next_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
)
from workspace.storage_deletion_models import StorageDeletionTask


class StorageDeletionEdgeCaseTests(TestCase):

    def create_task(
        self,
        *,
        status=StorageDeletionTask.Status.PENDING,
        attempts=0,
        next_attempt_at=None,
        lease_token=None,
        lease_expires_at=None,
    ):
        return StorageDeletionTask.objects.create(
            storage_backend=StorageDeletionTask.StorageBackend.LOCAL,
            storage_identity="isolated-test-storage",
            file_name=f"projects/tests/{uuid.uuid4().hex}.txt",
            status=status,
            attempts=attempts,
            next_attempt_at=(
                next_attempt_at
                if next_attempt_at is not None
                else timezone.now() - timedelta(minutes=1)
            ),
            lease_token=lease_token,
            lease_expires_at=lease_expires_at,
        )

    def test_pending_task_at_attempt_limit_is_not_claimed(self):
        task = self.create_task(attempts=MAX_ATTEMPTS)

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()
        self.assertEqual(task.attempts, MAX_ATTEMPTS)
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

    def test_expired_processing_task_at_limit_is_not_reclaimed(self):
        token = uuid.uuid4()

        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=MAX_ATTEMPTS,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()

        self.assertEqual(task.attempts, MAX_ATTEMPTS)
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

    def test_task_below_limit_can_be_claimed(self):
        task = self.create_task(attempts=MAX_ATTEMPTS - 1)

        result = claim_next_deletion_task()

        self.assertIsNotNone(result)

        task.refresh_from_db()
        self.assertEqual(task.attempts, MAX_ATTEMPTS)
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

    def test_exhausted_claim_can_complete_successfully(self):
        task = self.create_task(attempts=MAX_ATTEMPTS - 1)

        _, token = claim_next_deletion_task()

        self.assertTrue(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=token,
            )
        )

        task.refresh_from_db()
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )

    def test_exhausted_claim_failure_is_terminal(self):
        task = self.create_task(attempts=MAX_ATTEMPTS - 1)

        _, token = claim_next_deletion_task()

        self.assertTrue(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=token,
                error_code="STORAGE_ERROR",
            )
        )

        task.refresh_from_db()
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )
        self.assertEqual(task.attempts, MAX_ATTEMPTS)

    def test_expired_lease_cannot_complete(self):
        token = uuid.uuid4()

        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=1,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        self.assertFalse(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=token,
            )
        )

    def test_expired_lease_cannot_reschedule(self):
        token = uuid.uuid4()

        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=1,
            lease_token=token,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        self.assertFalse(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=token,
                error_code="STORAGE_ERROR",
            )
        )

    def test_reclaimed_task_rejects_old_worker_failure(self):
        task = self.create_task()

        _, old_token = claim_next_deletion_task()

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        _, new_token = claim_next_deletion_task()

        self.assertNotEqual(old_token, new_token)

        self.assertFalse(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=old_token,
                error_code="STORAGE_ERROR",
            )
        )

        task.refresh_from_db()
        self.assertEqual(task.lease_token, new_token)
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

    def test_retry_delay_cap(self):
        self.assertEqual(
            calculate_retry_delay(100),
            timedelta(minutes=1440),
        )

    def test_future_pending_task_is_not_claimed(self):
        task = self.create_task(
            next_attempt_at=timezone.now() + timedelta(hours=2),
        )

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()
        self.assertEqual(task.attempts, 0)

    def test_completed_task_remains_terminal(self):
        task = self.create_task(
            status=StorageDeletionTask.Status.COMPLETED,
            attempts=1,
        )

        self.assertIsNone(claim_next_deletion_task())

        task.refresh_from_db()
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
