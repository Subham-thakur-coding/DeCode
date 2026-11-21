
"""
Workspace resource deletion signals.

Register durable file cleanup for individual resource deletion,
queryset deletion, and project cascade deletion.

Physical storage deletion is never performed before database commit.
"""

import logging

from django.db import transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import WorkspaceResource
from .services.resources import (
    _attempt_immediate_resource_cleanup,
    _create_resource_deletion_task,
)


logger = logging.getLogger(__name__)


@receiver(
    pre_delete,
    sender=WorkspaceResource,
    dispatch_uid="workspace_resource_durable_file_cleanup",
)
def schedule_workspace_resource_cleanup(
    sender,
    instance,
    using,
    **kwargs,
):
    """
    Create a durable deletion task in the same database
    transaction that deletes the resource.

    This receiver handles:
    - WorkspaceResource.delete()
    - WorkspaceResource queryset deletion
    - Project cascade deletion
    - Django admin deletion

    Storage cleanup is attempted only after commit.

    A failed database transaction rolls back the deletion
    task and discards its on_commit callback.
    """

    deletion_task = _create_resource_deletion_task(
        instance,
        using=using,
    )

    if deletion_task is None:
        return

    task_id = deletion_task.pk
    storage = instance.file.storage

    def cleanup_after_commit():
        try:
            _attempt_immediate_resource_cleanup(
                task_id=task_id,
                storage=storage,
                using=using,
            )
        except Exception:
            logger.exception(
                "Unexpected workspace cleanup callback failure "
                "for task %s.",
                task_id,
            )

    transaction.on_commit(
        cleanup_after_commit,
        using=using,
    )
