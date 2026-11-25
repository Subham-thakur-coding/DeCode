"""
Workspace resource query, creation, and deletion services.

Physical file deletion is coordinated through durable database
tasks and lease-controlled storage operations.

WorkspaceResource pre_delete signals register cleanup for
individual deletion, queryset deletion, and project cascades.

File uploads use a durable StorageUploadIntent record that
is committed before the physical upload begins.

External file storage is not transactional. Unfinished upload
intents must be reconciled by a separate recovery worker.
"""

import logging
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from projects.models import Project

from ..file_validation import validate_workspace_file
from ..upload_security import inspect_workspace_upload
from ..models import (
    WorkspaceResource,
    workspace_resource_upload_path,
)
from ..permissions import (
    require_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)
from ..storage_deletion_models import StorageDeletionTask
from ..storage_upload_models import StorageUploadIntent
from .storage_upload_ownership import (
    register_active_upload,
    release_upload_ownership,
)
from .storage_deletion import (
    claim_specific_deletion_task,
    complete_deletion_task,
    fail_deletion_task,
)
from .storage_identity import (
    get_workspace_storage_identity,
    validate_workspace_storage_name,
    workspace_storage_identity_matches,
)


logger = logging.getLogger(__name__)


# ==========================================================
# RESOURCE QUERY SERVICES
# ==========================================================


def get_project_resources(*, project, user):
    """
    Return resources belonging to an authorized project.
    """

    require_workspace_access(
        project=project,
        user=user,
    )

    return (
        WorkspaceResource.objects
        .filter(project=project)
        .select_related("uploaded_by")
        .order_by("-created_at", "-id")
    )


def get_project_resource(*, project, user, resource_id):
    """
    Retrieve one resource from the authorized project.
    """

    require_workspace_access(
        project=project,
        user=user,
    )

    try:
        return (
            WorkspaceResource.objects
            .select_related("uploaded_by")
            .get(
                pk=resource_id,
                project=project,
            )
        )

    except WorkspaceResource.DoesNotExist as exc:
        raise Http404(
            "Resource not found."
        ) from exc


# ==========================================================
# LEGACY PRIVATE FILE CLEANUP
# ==========================================================


def _cleanup_failed_upload(resource):
    """
    Best-effort cleanup for legacy resource upload failures.

    Only a committed file with a verified storage identity
    may be deleted.

    Journal-managed uploads must not call this function.
    Their recovery requires a durable upload intent.
    """

    file_field = resource.file

    if not file_field:
        return

    if not file_field.name:
        return

    if not file_field._committed:
        return

    try:
        validate_workspace_storage_name(
            file_field.name,
        )

        if not resource.storage_backend:
            return

        if not resource.storage_identity:
            return

        if not workspace_storage_identity_matches(
            storage_backend=resource.storage_backend,
            storage_identity=resource.storage_identity,
            storage=file_field.storage,
        ):
            return

        file_field.storage.delete(
            file_field.name,
        )

    except Exception:
        logger.warning(
            "Best-effort workspace upload cleanup failed."
        )


# ==========================================================
# UPLOAD TRANSACTION CONTRACT
# ==========================================================


def _require_independent_upload_transaction():
    """
    Reject workspace uploads inside an existing transaction.

    Upload intents must commit independently before physical
    storage begins.

    An enclosing transaction could otherwise roll back
    an intent after the file has been uploaded.
    """

    connection = transaction.get_connection(
        using="default",
    )

    if connection.in_atomic_block:
        raise ValidationError(
            "Workspace file uploads cannot run inside "
            "an existing database transaction."
        )


# ==========================================================
# RESOURCE CREATION - FILE
# ==========================================================


def create_file_resource(
    *,
    project,
    user,
    title,
    uploaded_file,
    description="",
):
    """
    Create a private workspace file resource using a
    durable upload intent.

    Lifecycle:

    1. Reject an existing enclosing database transaction.
    2. Validate permissions and upload metadata.
    3. Commit the upload intent independently.
    4. Upload the exact registered storage filename.
    5. Atomically create the resource and commit its intent.

    A failure after intent registration leaves the intent
    available for recovery.

    No immediate physical deletion is attempted by this
    service after a journal-managed upload failure.
    """

    _require_independent_upload_transaction()

    # ------------------------------------------------------
    # VALIDATION AND PREPARATION
    # ------------------------------------------------------

    if not uploaded_file:
        raise ValidationError(
            "Please select a file."
        )

    # Authorize before performing potentially expensive inspection.
    current_project = Project.objects.get(pk=project.pk)

    require_workspace_writable(
        project=current_project,
        user=user,
    )

    validate_workspace_file(
        uploaded_file,
    )

    original_filename = Path(
        uploaded_file.name
    ).name[:255]

    # Validate project state and access before allocating
    # an upload intent. This transaction ends before the
    # independent journal record is created.
    with transaction.atomic():

        locked_project = (
            Project.objects
            .select_for_update()
            .get(pk=project.pk)
        )

        require_workspace_writable(
            project=locked_project,
            user=user,
        )

        resource = WorkspaceResource(
            project=locked_project,
            uploaded_by=user,
            title=title,
            description=description,
            resource_type=(
                WorkspaceResource.ResourceType.FILE
            ),
            file=uploaded_file,
            original_filename=original_filename,
            file_size=uploaded_file.size,
        )

        # Validate the resource before registering a
        # durable intent or writing a physical file.
        resource.full_clean()

        storage = resource.file.storage

        storage_backend, storage_identity = (
            get_workspace_storage_identity(
                storage=storage,
            )
        )

        file_name = workspace_resource_upload_path(
            resource,
            original_filename,
        )

        validate_workspace_storage_name(
            file_name,
        )

        if len(file_name) > 500:
            raise ValidationError(
                "Workspace storage filename is too long."
            )

    # Inspect outside database transactions and before any
    # durable upload intent or physical storage operation.
    verified_upload = inspect_workspace_upload(uploaded_file)

    # Project access may have changed during inspection.
    with transaction.atomic():
        locked_project = (
            Project.objects
            .select_for_update()
            .get(pk=project.pk)
        )

        require_workspace_writable(
            project=locked_project,
            user=user,
        )

    # ------------------------------------------------------
    # DURABLE UPLOAD INTENT
    # ------------------------------------------------------

    # This INSERT runs outside the preceding transaction.
    # In normal autocommit mode, it is committed before
    # save_exact() can begin.
    intent, upload_owner_token = register_active_upload(
        storage_backend=storage_backend,
        storage_identity=storage_identity,
        file_name=file_name,
    )

    # ------------------------------------------------------
    # EXACT PHYSICAL UPLOAD
    # ------------------------------------------------------

    # Do not catch and suppress upload errors.
    #
    # If storage raises, the REGISTERED intent remains
    # durable for the future recovery worker.
    #
    # save_exact() must never rename the registered path.
    with verified_upload.open_upload() as approved:
        saved_name = storage.save_exact(
            file_name,
            approved,
        )

    if saved_name != file_name:
        raise ValidationError(
            "Workspace storage returned an unexpected "
            "upload filename."
        )

    # ------------------------------------------------------
    # RESOURCE AND JOURNAL COMMIT
    # ------------------------------------------------------

    # A project can change state while the physical upload
    # is in progress. Recheck permissions and writability.
    #
    # Resource creation and journal completion must commit
    # together or roll back together.
    try:
        with transaction.atomic():

            locked_project = (
                Project.objects
                .select_for_update()
                .get(pk=project.pk)
            )

            require_workspace_writable(
                project=locked_project,
                user=user,
            )

            resource = WorkspaceResource(
                project=locked_project,
                uploaded_by=user,
                title=title,
                description=description,
                resource_type=(
                    WorkspaceResource.ResourceType.FILE
                ),
                file=file_name,
                original_filename=original_filename,
                file_size=verified_upload.size,
                storage_backend=storage_backend,
                storage_identity=storage_identity,
            )

            # Assigning a filename string creates a committed
            # FieldFile reference. Django must not upload again.
            from security.reference_authorization import authorize_stored_reference
            with authorize_stored_reference(
                resource,
                field_name="file",
                file_name=file_name,
                storage=resource.file.storage,
                storage_backend=resource.storage_backend,
                storage_identity=resource.storage_identity,
                size_bytes=verified_upload.size,
            ):
                resource.save()

            updated = StorageUploadIntent.objects.filter(
                pk=intent.pk,
                status=StorageUploadIntent.Status.REGISTERED,
                resource_id__isnull=True,
                upload_owner_token=upload_owner_token,
                upload_owner_state=StorageUploadIntent.UploadOwnerState.ACTIVE,
                lease_token__isnull=True,
                lease_expires_at__isnull=True,
            ).update(
                status=StorageUploadIntent.Status.COMMITTED,
                resource_id=resource.pk,
                completed_at=timezone.now(),
                updated_at=timezone.now(),
            )

            if updated != 1:
                raise ValidationError(
                    "Workspace upload intent could not be "
                    "committed."
                )

            return resource

    except Exception:
        # save_exact() has returned the exact registered name.
        # The finalization transaction has exited and rolled back.
        # Release only our own still-ACTIVE, uncommitted intent.
        # A fenced or leased intent cannot be released by this owner.
        # Never delete a physical object here.
        try:
            release_upload_ownership(
                intent_id=intent.pk,
                owner_token=upload_owner_token,
            )
        except Exception:
            logger.exception(
                "Failed to release upload ownership after "
                "resource finalization error (intent=%s)",
                intent.pk,
            )
        raise


# ==========================================================
# RESOURCE CREATION - LINK
# ==========================================================


def create_link_resource(
    *,
    project,
    user,
    title,
    external_url,
    description="",
):
    """
    Create an external link resource.

    Only authorized members of writable projects
    may create links.
    """

    with transaction.atomic():

        locked_project = (
            Project.objects
            .select_for_update()
            .get(pk=project.pk)
        )

        require_workspace_writable(
            project=locked_project,
            user=user,
        )

        resource = WorkspaceResource(
            project=locked_project,
            uploaded_by=user,
            title=title,
            description=description,
            resource_type=(
                WorkspaceResource.ResourceType.LINK
            ),
            external_url=external_url,
        )

        resource.save()

        return resource


# ==========================================================
# DURABLE RESOURCE DELETION
# ==========================================================


def _create_resource_deletion_task(resource, *, using=None):
    """
    Create a durable deletion task within the database
    transaction that removes the resource.

    Links and resources without a file return None.

    Legacy resources with missing storage identity, or
    resources whose identity no longer matches the active
    storage configuration, are not automatically deleted.

    Such resources require separate reconciliation.
    """

    if (
        resource.resource_type
        != WorkspaceResource.ResourceType.FILE
    ):
        return None

    file_field = resource.file

    if not file_field or not file_field.name:
        return None

    if (
        not resource.storage_backend
        or not resource.storage_identity
    ):
        return None

    validate_workspace_storage_name(
        file_field.name,
    )

    if not workspace_storage_identity_matches(
        storage_backend=resource.storage_backend,
        storage_identity=resource.storage_identity,
        storage=file_field.storage,
    ):
        return None

    manager = StorageDeletionTask.objects

    if using is not None:
        manager = manager.using(using)

    return manager.create(
        storage_backend=resource.storage_backend,
        storage_identity=resource.storage_identity,
        file_name=file_field.name,
        status=StorageDeletionTask.Status.PENDING,
    )


# ==========================================================
# LEASE-SAFE IMMEDIATE CLEANUP
# ==========================================================


def _attempt_immediate_resource_cleanup(
    *,
    task_id,
    storage,
    using=None,
):
    """
    Attempt cleanup of one specific task after commit.

    The task must be claimed using a database lease.

    Completion and failure are recorded only by the
    holder of the valid lease token.

    Exceptions are contained because the resource
    database transaction has already committed.
    """

    if using is not None and using != "default":
        logger.warning(
            "Workspace cleanup task %s uses database %s; "
            "the current lease service supports the default "
            "database only.",
            task_id,
            using,
        )
        return

    try:
        claimed = claim_specific_deletion_task(
            task_id=task_id,
        )

    except Exception:
        logger.exception(
            "Unable to claim workspace deletion task %s.",
            task_id,
        )
        return

    if claimed is None:
        return

    task, lease_token = claimed

    try:
        validate_workspace_storage_name(
            task.file_name,
        )

    except Exception:
        _record_cleanup_failure(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="INVALID_STORAGE_NAME",
        )
        return

    try:
        identity_matches = (
            workspace_storage_identity_matches(
                storage_backend=task.storage_backend,
                storage_identity=task.storage_identity,
                storage=storage,
            )
        )

    except Exception:
        identity_matches = False

    if not identity_matches:
        _record_cleanup_failure(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="STORAGE_IDENTITY_MISMATCH",
        )
        return

    try:
        storage.delete(
            task.file_name,
        )

    except Exception:
        logger.warning(
            "Workspace physical deletion failed for task %s.",
            task.pk,
        )

        _record_cleanup_failure(
            task_id=task.pk,
            lease_token=lease_token,
            error_code="STORAGE_DELETE_FAILED",
        )
        return

    try:
        completed = complete_deletion_task(
            task_id=task.pk,
            lease_token=lease_token,
        )

    except Exception:
        logger.exception(
            "Unable to complete workspace deletion task %s.",
            task.pk,
        )
        return

    if not completed:
        logger.warning(
            "Workspace deletion task %s was not completed "
            "because its lease is no longer valid.",
            task.pk,
        )


def _record_cleanup_failure(
    *,
    task_id,
    lease_token,
    error_code,
):
    """
    Safely record a sanitized deletion failure.

    Failure to update the database must not raise from
    an already committed deletion callback.
    """

    try:
        recorded = fail_deletion_task(
            task_id=task_id,
            lease_token=lease_token,
            error_code=error_code,
        )

    except Exception:
        logger.exception(
            "Unable to record workspace deletion failure "
            "for task %s.",
            task_id,
        )
        return

    if not recorded:
        logger.warning(
            "Workspace deletion failure could not be "
            "recorded because task %s lost its lease.",
            task_id,
        )


# ==========================================================
# RESOURCE DELETION
# ==========================================================


def delete_project_resource(
    *,
    project,
    user,
    resource_id,
):
    """
    Delete a workspace resource.

    Rules:
    - Only the project owner may delete.
    - Completed workspaces are read-only.
    - The resource must belong to the specified project.
    - Database deletion occurs inside a transaction.
    - The pre_delete signal creates the durable cleanup task.
    - Physical cleanup starts only after commit.
    - Immediate cleanup acquires a specific task lease.
    - Failures use the existing retry policy.

    Unknown or mismatched storage identities are never
    guessed or physically deleted automatically.
    """

    with transaction.atomic():

        locked_project = (
            Project.objects
            .select_for_update()
            .get(pk=project.pk)
        )

        require_workspace_owner(
            project=locked_project,
            user=user,
        )

        try:
            resource = (
                WorkspaceResource.objects
                .select_for_update()
                .get(
                    pk=resource_id,
                    project=locked_project,
                )
            )

        except WorkspaceResource.DoesNotExist as exc:
            raise Http404(
                "Resource not found."
            ) from exc

        # The WorkspaceResource pre_delete signal is the
        # single source of durable deletion task creation.
        resource.delete()
