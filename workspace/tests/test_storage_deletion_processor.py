
"""
Tests for the durable storage deletion task lifecycle.

These tests use Django's isolated test database.
They do not delete files or contact Appwrite.
"""

import uuid
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from workspace.storage_deletion_models import StorageDeletionTask
from workspace.services.storage_deletion import (
    MAX_ATTEMPTS,
    calculate_retry_delay,
    claim_next_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
)


class StorageDeletionProcessorTests(TestCase):

    def create_task(
        self,
        *,
        status=StorageDeletionTask.Status.PENDING,
        next_attempt_at=None,
        lease_expires_at=None,
        lease_token=None,
        attempts=0,
    ):
        return StorageDeletionTask.objects.create(
            storage_backend=StorageDeletionTask.StorageBackend.LOCAL,
            storage_identity="test-storage-only",
            file_name=f"projects/test/{uuid.uuid4().hex}.txt",
            status=status,
            next_attempt_at=(
                next_attempt_at
                if next_attempt_at is not None
                else timezone.now() - timedelta(minutes=1)
            ),
            lease_expires_at=lease_expires_at,
            lease_token=lease_token,
            attempts=attempts,
        )

    def test_retry_delay_increases(self):
        self.assertEqual(
            calculate_retry_delay(1),
            timedelta(minutes=1),
        )
        self.assertEqual(
            calculate_retry_delay(2),
            timedelta(minutes=2),
        )
        self.assertEqual(
            calculate_retry_delay(3),
            timedelta(minutes=4),
        )

    def test_retry_delay_is_capped(self):
        self.assertLessEqual(
            calculate_retry_delay(100),
            timedelta(hours=24),
        )

    def test_claim_pending_task(self):
        task = self.create_task()

        result = claim_next_deletion_task()

        self.assertIsNotNone(result)

        claimed_task, token = result

        self.assertEqual(claimed_task.pk, task.pk)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )
        self.assertEqual(task.lease_token, token)
        self.assertEqual(task.attempts, 1)
        self.assertGreater(
            task.lease_expires_at,
            timezone.now(),
        )

    def test_future_task_is_not_claimed(self):
        self.create_task(
            next_attempt_at=(
                timezone.now() + timedelta(hours=1)
            )
        )

        self.assertIsNone(claim_next_deletion_task())

    def test_claim_does_not_claim_same_active_task_twice(self):
        self.create_task()

        first = claim_next_deletion_task()
        second = claim_next_deletion_task()

        self.assertIsNotNone(first)
        self.assertIsNone(second)

    def test_expired_lease_can_be_reclaimed(self):
        old_token = uuid.uuid4()

        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=old_token,
            lease_expires_at=(
                timezone.now() - timedelta(minutes=1)
            ),
            attempts=1,
        )

        result = claim_next_deletion_task()

        self.assertIsNotNone(result)

        _, new_token = result

        self.assertNotEqual(old_token, new_token)

        task.refresh_from_db()

        self.assertEqual(task.attempts, 2)
        self.assertEqual(task.lease_token, new_token)

    def test_active_lease_cannot_be_reclaimed(self):
        self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=uuid.uuid4(),
            lease_expires_at=(
                timezone.now() + timedelta(minutes=5)
            ),
            attempts=1,
        )

        self.assertIsNone(claim_next_deletion_task())

    def test_complete_task(self):
        task = self.create_task()
        _, token = claim_next_deletion_task()

        result = complete_deletion_task(
            task_id=task.pk,
            lease_token=token,
        )

        self.assertTrue(result)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
        self.assertIsNotNone(task.completed_at)
        self.assertIsNone(task.lease_token)
        self.assertIsNone(task.lease_expires_at)

    def test_wrong_token_cannot_complete_task(self):
        task = self.create_task()
        claim_next_deletion_task()

        result = complete_deletion_task(
            task_id=task.pk,
            lease_token=uuid.uuid4(),
        )

        self.assertFalse(result)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

    def test_stale_worker_cannot_complete_reclaimed_task(self):
        task = self.create_task()
        _, old_token = claim_next_deletion_task()

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            )
        )

        _, new_token = claim_next_deletion_task()

        self.assertFalse(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=old_token,
            )
        )

        self.assertTrue(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=new_token,
            )
        )

    def test_failure_reschedules_task(self):
        task = self.create_task()
        _, token = claim_next_deletion_task()

        before = timezone.now()

        result = fail_deletion_task(
            task_id=task.pk,
            lease_token=token,
            error_code="STORAGE_UNAVAILABLE",
        )

        self.assertTrue(result)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )
        self.assertEqual(
            task.last_error_code,
            "STORAGE_UNAVAILABLE",
        )
        self.assertGreater(
            task.next_attempt_at,
            before,
        )
        self.assertIsNone(task.lease_token)

    def test_failure_at_max_attempts_is_terminal(self):
        task = self.create_task(
            attempts=MAX_ATTEMPTS - 1,
        )

        _, token = claim_next_deletion_task()

        result = fail_deletion_task(
            task_id=task.pk,
            lease_token=token,
            error_code="STORAGE_UNAVAILABLE",
        )

        self.assertTrue(result)

        task.refresh_from_db()

        self.assertEqual(task.attempts, MAX_ATTEMPTS)
        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )

    def test_wrong_token_cannot_reschedule_task(self):
        task = self.create_task()
        claim_next_deletion_task()

        result = fail_deletion_task(
            task_id=task.pk,
            lease_token=uuid.uuid4(),
            error_code="STORAGE_UNAVAILABLE",
        )

        self.assertFalse(result)

    def test_invalid_error_code_is_rejected(self):
        task = self.create_task()
        _, token = claim_next_deletion_task()

        for invalid_code in (
            "",
            "contains spaces",
            "lowercase",
            "ERROR: secret information",
        ):
            with self.subTest(code=invalid_code):
                with self.assertRaises(ValueError):
                    fail_deletion_task(
                        task_id=task.pk,
                        lease_token=token,
                        error_code=invalid_code,
                    )

    def test_completed_task_is_not_claimed_again(self):
        task = self.create_task()
        _, token = claim_next_deletion_task()

        self.assertTrue(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=token,
            )
        )

        self.assertIsNone(claim_next_deletion_task())

    def test_failed_task_is_not_claimed_again(self):
        self.create_task(
            status=StorageDeletionTask.Status.FAILED,
            attempts=MAX_ATTEMPTS,
        )

        self.assertIsNone(claim_next_deletion_task())

    def test_empty_queue_returns_none(self):
        self.assertIsNone(claim_next_deletion_task())
