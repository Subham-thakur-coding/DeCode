
import logging

from django.core.exceptions import SuspiciousFileOperation

from workspace.services.storage_deletion import (
    claim_next_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
)
from workspace.services.storage_identity import (
    validate_workspace_storage_name,
    workspace_storage_identity_matches,
)
from workspace.storage import WorkspacePrivateStorage


logger = logging.getLogger(__name__)


def process_next_storage_deletion(*, storage=None):
    """
    Process one eligible durable workspace deletion task.

    Returns True when a task was claimed, otherwise False.

    Uses a database lease to prevent concurrent workers
    from completing the same task simultaneously.
    """

    claimed = claim_next_deletion_task()

    if claimed is None:
        return False

    task, lease_token = claimed

    if storage is None:
        storage = WorkspacePrivateStorage()

    try:
        validate_workspace_storage_name(task.file_name)

    except SuspiciousFileOperation:
        fail_deletion_task(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="INVALID_STORAGE_NAME",
        )
        return True

    try:
        identity_matches = workspace_storage_identity_matches(
            storage_backend=task.storage_backend,
            storage_identity=task.storage_identity,
            storage=storage,
        )

    except Exception:
        identity_matches = False

    if not identity_matches:
        fail_deletion_task(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="STORAGE_IDENTITY_MISMATCH",
        )
        return True

    try:
        storage.delete(task.file_name)

    except Exception:
        logger.warning(
            "Workspace storage deletion failed for task %s",
            task.pk,
        )

        fail_deletion_task(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="STORAGE_DELETE_FAILED",
        )
        return True

    completed = complete_deletion_task(
        task_id=task.pk,
        lease_token=lease_token,
    )

    if not completed:
        logger.warning(
            "Workspace deletion task %s lost its lease.",
            task.pk,
        )

    return True


def process_storage_deletion_batch(*, limit=25, storage=None):
    """
    Process a bounded batch of eligible deletion tasks.

    Suitable for a scheduled management command.
    """

    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError(
            "Batch limit must be between 1 and 100."
        )

    processed = 0

    for _ in range(limit):
        if not process_next_storage_deletion(storage=storage):
            break

        processed += 1

    return processed
