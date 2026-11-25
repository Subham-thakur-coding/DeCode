
"""
Integration tests for interrupted workspace storage deletion workers.

All tests use an isolated Django test database and temporary
local file storage. No Appwrite requests or production files
are involved.
"""

import uuid
from datetime import timedelta
from tempfile import TemporaryDirectory

from django.core.files.base import ContentFile
from django.test import TestCase
from django.utils import timezone

from workspace.services.storage_deletion import (
    EXPIRED_FINAL_ATTEMPT_ERROR,
    MAX_ATTEMPTS,
    claim_next_deletion_task,
    claim_specific_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
    reconcile_expired_deletion_tasks,
)
from workspace.services.storage_deletion_worker import (
    process_next_storage_deletion,
)
from workspace.services.storage_identity import (
    get_workspace_storage_identity,
)
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_deletion_models import StorageDeletionTask

from security.tests.approved_uploads import approved_fixture_file


class StorageDeletionCrashRecoveryTests(TestCase):

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        self.backend, self.identity = (
            get_workspace_storage_identity(self.storage)
        )

    def create_task(self, *, attempts=0):
        file_name = self.storage.save(
            f"projects/crash-recovery/{uuid.uuid4().hex}.txt",
            approved_fixture_file(ContentFile(b"Crash recovery test content")),
        )

        task = StorageDeletionTask.objects.create(
            storage_backend=self.backend,
            storage_identity=self.identity,
            file_name=file_name,
            status=StorageDeletionTask.Status.PENDING,
            attempts=attempts,
            next_attempt_at=(
                timezone.now() - timedelta(minutes=1)
            ),
        )

        return task

    def expire_lease(self, task):
        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            lease_expires_at=(
                timezone.now() - timedelta(seconds=1)
            )
        )

    def test_interrupted_worker_is_recovered(self):
        task = self.create_task()

        first_claim = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(first_claim)

        _, old_token = first_claim

        self.assertTrue(self.storage.exists(task.file_name))

        # Simulate a worker disappearing before deleting the file.
        self.expire_lease(task)

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertTrue(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
        self.assertEqual(task.attempts, 2)
        self.assertFalse(self.storage.exists(task.file_name))

        self.assertFalse(
            complete_deletion_task(
                task_id=task.pk,
                lease_token=old_token,
            )
        )

    def test_active_lease_is_not_stolen(self):
        task = self.create_task()

        claim = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(claim)

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertFalse(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )
        self.assertEqual(task.attempts, 1)
        self.assertTrue(self.storage.exists(task.file_name))

    def test_expired_final_attempt_becomes_terminal(self):
        task = self.create_task(
            attempts=MAX_ATTEMPTS - 1,
        )

        claim = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(claim)

        self.expire_lease(task)

        reconciled = reconcile_expired_deletion_tasks()

        self.assertEqual(reconciled, 1)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )
        self.assertEqual(task.attempts, MAX_ATTEMPTS)
        self.assertEqual(
            task.last_error_code,
            EXPIRED_FINAL_ATTEMPT_ERROR,
        )
        self.assertIsNone(task.lease_token)
        self.assertIsNone(task.lease_expires_at)

        self.assertTrue(self.storage.exists(task.file_name))

    def test_worker_reconciles_expired_final_attempt(self):
        task = self.create_task(
            attempts=MAX_ATTEMPTS - 1,
        )

        self.assertIsNotNone(
            claim_specific_deletion_task(task_id=task.pk)
        )

        self.expire_lease(task)

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertFalse(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )
        self.assertEqual(
            task.last_error_code,
            EXPIRED_FINAL_ATTEMPT_ERROR,
        )

        self.assertTrue(self.storage.exists(task.file_name))

    def test_expired_worker_cannot_report_failure(self):
        task = self.create_task()

        _, old_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.expire_lease(task)

        self.assertFalse(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=old_token,
                error_code="INTERRUPTED_WORKER",
            )
        )

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

    def test_reclaimed_task_rejects_old_completion(self):
        task = self.create_task()

        _, old_token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.expire_lease(task)

        reclaimed = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertIsNotNone(reclaimed)

        _, new_token = reclaimed

        self.assertNotEqual(old_token, new_token)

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

    def test_failed_attempt_can_retry_after_due_time(self):
        task = self.create_task()

        _, token = claim_specific_deletion_task(
            task_id=task.pk,
        )

        self.assertTrue(
            fail_deletion_task(
                task_id=task.pk,
                lease_token=token,
                error_code="STORAGE_DELETE_FAILED",
            )
        )

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

        self.assertGreater(
            task.next_attempt_at,
            timezone.now(),
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            next_attempt_at=(
                timezone.now() - timedelta(seconds=1)
            )
        )

        self.assertIsNotNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

        task.refresh_from_db()
        self.assertEqual(task.attempts, 2)

    def test_reconciliation_is_idempotent(self):
        task = self.create_task(
            attempts=MAX_ATTEMPTS - 1,
        )

        self.assertIsNotNone(
            claim_specific_deletion_task(task_id=task.pk)
        )

        self.expire_lease(task)

        first = reconcile_expired_deletion_tasks()
        second = reconcile_expired_deletion_tasks()

        self.assertEqual(first, 1)
        self.assertEqual(second, 0)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )

    def test_expired_nonfinal_task_is_not_terminal(self):
        task = self.create_task()

        self.assertIsNotNone(
            claim_specific_deletion_task(task_id=task.pk)
        )

        self.expire_lease(task)

        reconciled = reconcile_expired_deletion_tasks()

        self.assertEqual(reconciled, 0)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

        self.assertIsNotNone(
            claim_next_deletion_task()
        )

        task.refresh_from_db()

        self.assertEqual(task.attempts, 2)

    def test_completed_task_remains_completed(self):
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

        self.assertEqual(
            reconcile_expired_deletion_tasks(),
            0,
        )

        self.assertIsNone(
            claim_specific_deletion_task(
                task_id=task.pk,
            )
        )

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )
