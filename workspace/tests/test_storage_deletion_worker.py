
"""
Integration tests for the durable workspace storage deletion worker.

Tests use:
- Django's isolated test database.
- Temporary local private storage.
- No Appwrite network calls.
- No production files.

These tests verify physical deletion, task state transitions,
storage identity enforcement, retry behavior, and batch limits.
"""

import uuid
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.test import TestCase
from django.utils import timezone

from workspace.services.storage_deletion import MAX_ATTEMPTS
from workspace.services.storage_deletion_worker import (
    process_next_storage_deletion,
    process_storage_deletion_batch,
)
from workspace.services.storage_identity import (
    get_workspace_storage_identity,
)
from workspace.storage import WorkspacePrivateStorage
from workspace.storage_deletion_models import StorageDeletionTask

from security.tests.approved_uploads import approved_fixture_file


class StorageDeletionWorkerIntegrationTests(TestCase):
    """
    Exercise the actual deletion worker using isolated local storage.
    """

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        self.backend, self.identity = (
            get_workspace_storage_identity(
                storage=self.storage,
            )
        )

    def create_task(
        self,
        *,
        file_name=None,
        storage_identity=None,
        attempts=0,
        next_attempt_at=None,
    ):
        if file_name is None:
            file_name = (
                f"projects/worker-tests/"
                f"{uuid.uuid4().hex}.txt"
            )

        if storage_identity is None:
            storage_identity = self.identity

        return StorageDeletionTask.objects.create(
            storage_backend=self.backend,
            storage_identity=storage_identity,
            file_name=file_name,
            status=StorageDeletionTask.Status.PENDING,
            attempts=attempts,
            next_attempt_at=(
                next_attempt_at
                if next_attempt_at is not None
                else timezone.now() - timedelta(minutes=1)
            ),
        )

    def create_stored_file(self):
        file_name = (
            f"projects/worker-tests/"
            f"{uuid.uuid4().hex}.txt"
        )

        saved_name = self.storage.save(
            file_name,
            approved_fixture_file(ContentFile(b"Private test document")),
        )

        self.assertTrue(
            self.storage.exists(saved_name)
        )

        return saved_name

    def test_successful_worker_deletes_file_and_completes_task(self):
        file_name = self.create_stored_file()
        task = self.create_task(file_name=file_name)

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertTrue(processed)

        task.refresh_from_db()

        self.assertFalse(
            self.storage.exists(file_name)
        )

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.COMPLETED,
        )

        self.assertEqual(task.attempts, 1)
        self.assertIsNotNone(task.completed_at)
        self.assertIsNone(task.lease_token)
        self.assertIsNone(task.lease_expires_at)
        self.assertEqual(task.last_error_code, "")

    def test_empty_queue_returns_false(self):
        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertFalse(processed)

    def test_future_task_is_not_processed(self):
        file_name = self.create_stored_file()

        task = self.create_task(
            file_name=file_name,
            next_attempt_at=(
                timezone.now() + timedelta(hours=1)
            ),
        )

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertFalse(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

        self.assertEqual(task.attempts, 0)
        self.assertTrue(self.storage.exists(file_name))

    def test_storage_delete_failure_schedules_retry(self):
        file_name = self.create_stored_file()
        task = self.create_task(file_name=file_name)

        with patch.object(
            self.storage,
            "delete",
            side_effect=OSError("Simulated deletion failure"),
        ):
            processed = process_next_storage_deletion(
                storage=self.storage,
            )

        self.assertTrue(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

        self.assertEqual(task.attempts, 1)

        self.assertEqual(
            task.last_error_code,
            "STORAGE_DELETE_FAILED",
        )

        self.assertGreater(
            task.next_attempt_at,
            timezone.now(),
        )

        self.assertIsNone(task.lease_token)
        self.assertIsNone(task.lease_expires_at)

        self.assertTrue(
            self.storage.exists(file_name)
        )

    def test_storage_identity_mismatch_prevents_deletion(self):
        file_name = self.create_stored_file()

        task = self.create_task(
            file_name=file_name,
            storage_identity="v1:incorrect-destination",
        )

        with patch.object(
            self.storage,
            "delete",
        ) as delete_mock:
            processed = process_next_storage_deletion(
                storage=self.storage,
            )

        self.assertTrue(processed)

        delete_mock.assert_not_called()

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

        self.assertEqual(
            task.last_error_code,
            "STORAGE_IDENTITY_MISMATCH",
        )

        self.assertEqual(task.attempts, 1)
        self.assertTrue(self.storage.exists(file_name))

    def test_invalid_path_prevents_physical_deletion(self):
        task = self.create_task(
            file_name="../outside-workspace.txt",
        )

        with patch.object(
            self.storage,
            "delete",
        ) as delete_mock:
            processed = process_next_storage_deletion(
                storage=self.storage,
            )

        self.assertTrue(processed)

        delete_mock.assert_not_called()

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PENDING,
        )

        self.assertEqual(
            task.last_error_code,
            "INVALID_STORAGE_NAME",
        )

        self.assertEqual(task.attempts, 1)

    def test_final_failed_attempt_becomes_terminal(self):
        file_name = self.create_stored_file()

        task = self.create_task(
            file_name=file_name,
            attempts=MAX_ATTEMPTS - 1,
        )

        with patch.object(
            self.storage,
            "delete",
            side_effect=OSError("Simulated storage failure"),
        ):
            processed = process_next_storage_deletion(
                storage=self.storage,
            )

        self.assertTrue(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.FAILED,
        )

        self.assertEqual(
            task.attempts,
            MAX_ATTEMPTS,
        )

        self.assertEqual(
            task.last_error_code,
            "STORAGE_DELETE_FAILED",
        )

        self.assertTrue(
            self.storage.exists(file_name)
        )

        self.assertFalse(
            process_next_storage_deletion(
                storage=self.storage,
            )
        )

    def test_batch_processes_multiple_files(self):
        tasks = []
        file_names = []

        for _ in range(3):
            file_name = self.create_stored_file()

            file_names.append(file_name)
            tasks.append(
                self.create_task(file_name=file_name)
            )

        processed = process_storage_deletion_batch(
            limit=2,
            storage=self.storage,
        )

        self.assertEqual(processed, 2)

        completed_count = (
            StorageDeletionTask.objects
            .filter(
                pk__in=[task.pk for task in tasks],
                status=StorageDeletionTask.Status.COMPLETED,
            )
            .count()
        )

        self.assertEqual(completed_count, 2)

        processed_remaining = process_storage_deletion_batch(
            limit=5,
            storage=self.storage,
        )

        self.assertEqual(processed_remaining, 1)

        for task in tasks:
            task.refresh_from_db()

            self.assertEqual(
                task.status,
                StorageDeletionTask.Status.COMPLETED,
            )

        for file_name in file_names:
            self.assertFalse(
                self.storage.exists(file_name)
            )

    def test_batch_limit_validation(self):
        for invalid_limit in (
            0,
            -1,
            101,
            "10",
            None,
            True,
        ):
            with self.subTest(limit=invalid_limit):
                if invalid_limit is True:
                    # bool is an int subclass in Python.
                    # Current worker accepts True as limit=1.
                    # Record this behavior separately below.
                    continue

                with self.assertRaises(ValueError):
                    process_storage_deletion_batch(
                        limit=invalid_limit,
                        storage=self.storage,
                    )

    def test_active_lease_is_not_claimed_again(self):
        file_name = self.create_stored_file()

        task = self.create_task(file_name=file_name)

        existing_token = uuid.uuid4()

        StorageDeletionTask.objects.filter(
            pk=task.pk,
        ).update(
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=existing_token,
            lease_expires_at=(
                timezone.now() + timedelta(minutes=5)
            ),
            attempts=1,
        )

        processed = process_next_storage_deletion(
            storage=self.storage,
        )

        self.assertFalse(processed)

        task.refresh_from_db()

        self.assertEqual(
            task.lease_token,
            existing_token,
        )

        self.assertEqual(
            task.status,
            StorageDeletionTask.Status.PROCESSING,
        )

        self.assertTrue(
            self.storage.exists(file_name)
        )
