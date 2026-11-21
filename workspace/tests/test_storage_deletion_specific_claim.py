
"""
Tests for specific-task durable storage deletion claims.

These tests verify lease ownership and task-state transitions
without performing physical file deletion or contacting Appwrite.
"""

import uuid
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from workspace.services.storage_deletion import (
    MAX_ATTEMPTS,
    claim_specific_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
)
from workspace.storage_deletion_models import StorageDeletionTask


class SpecificStorageDeletionClaimTests(TestCase):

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
            storage_identity="specific-claim-test-storage",
            file_name=(
                f"projects/specific-claim/"
                f"{uuid.uuid4().hex}.txt"
            ),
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

    def test_specific_pending_task_can_be_claimed(self):
        task = self.create_task()

        claimed = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(claimed)

        claimed_task, token = claimed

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

    def test_second_claim_cannot_take_active_lease(self):
        task = self.create_task()

        first = claim_specific_deletion_task(
            task_id=task.pk,
        )
        second = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(first)
        self.assertIsNone(second)

        task.refresh_from_db()
        self.assertEqual(task.attempts, 1)

    def test_specific_claim_does_not_claim_another_task(self):
        target = self.create_task()
        unrelated = self.create_task()

        claimed = claim_specific_deletion_task(
            task_id=target.pk,
        )

        self.assertIsNotNone(claimed)

        unrelated.refresh_from_db()

        self.assertEqual(
            unrelated.status,
            StorageDeletionTask.Status.PENDING,
        )
        self.assertEqual(unrelated.attempts, 0)
        self.assertIsNone(unrelated.lease_token)

    def test_future_retry_cannot_be_claimed_early(self):
        task = self.create_task(
            next_attempt_at=(
                timezone.now() + timedelta(hours=1)
            ),
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

        task.refresh_from_db()
        self.assertEqual(task.attempts, 0)

    def test_expired_lease_can_be_reclaimed(self):
        old_token = uuid.uuid4()

        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=1,
            lease_token=old_token,
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            ),
        )

        claimed = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(claimed)

        _, new_token = claimed

        self.assertNotEqual(old_token, new_token)

        task.refresh_from_db()
        self.assertEqual(task.attempts, 2)
        self.assertEqual(task.lease_token, new_token)

    def test_stale_token_cannot_complete_reclaimed_task(self):
        task = self.create_task()

        _, old_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            )
        )

        _, new_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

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

    def test_stale_token_cannot_reschedule_reclaimed_task(self):
        task = self.create_task()

        _, old_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            )
        )

        _, new_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertFalse(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=old_token,
                error_code="STALE_WORKER",
            )
        )

        task.refresh_from_db()
        self.assertEqual(task.lease_token, new_token)

    def test_missing_task_returns_none(self):
        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=uuid.uuid4(),
            )
        )

    def test_completed_task_cannot_be_reclaimed(self):
        task = self.create_task()

        _, token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertTrue(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=token,
            )
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

    def test_failed_task_cannot_be_reclaimed(self):
        task = self.create_task(
            status=StorageDeletionTask.Status.FAILED,
            attempts=MAX_ATTEMPTS,
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

    def test_exhausted_expired_lease_cannot_be_reclaimed(self):
        task = self.create_task(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts=MAX_ATTEMPTS,
            lease_token=uuid.uuid4(),
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            ),
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

        task.refresh_from_db()
        self.assertEqual(task.attempts, MAX_ATTEMPTS)

    def test_final_attempt_can_be_claimed(self):
        task = self.create_task(
            attempts=MAX_ATTEMPTS - 1,
        )

        claimed = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(claimed)

        task.refresh_from_db()
        self.assertEqual(task.attempts, MAX_ATTEMPTS)
