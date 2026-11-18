
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404

from projects.models import Project

from ..file_validation import validate_workspace_file
from ..models import WorkspaceResource
from ..permissions import (
    require_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)


# ==========================================================
# RESOURCE QUERY SERVICES
# ==========================================================


def get_project_resources(*, project, user):
    """
    Return resources belonging to a project.

    Only the project owner and accepted members may access
    workspace resources.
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

    Resources belonging to other projects are not accessible
    through this service.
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
# PRIVATE FILE CLEANUP
# ==========================================================


def _cleanup_failed_upload(resource):
    """
    Remove a newly stored file if resource.save() failed.

    Only clean up files that Django marked as committed to
    storage. Never delete a file merely because an uploaded
    filename was supplied.
    """

    file_field = resource.file

    if not file_field:
        return

    if not file_field.name:
        return

    if not file_field._committed:
        return

    storage = file_field.storage
    stored_name = file_field.name

    try:
        storage.delete(stored_name)

    except OSError:
        # A failed cleanup must not hide the original
        # database or validation exception.
        pass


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
    Create a private workspace file resource.

    Rules:
    - Only authorized members may upload.
    - Completed projects are read-only.
    - Uploaded files must pass validation.
    - Files use the model's private storage backend.
    - Attempt cleanup if saving fails.

    Important:
    Filesystem writes are not part of the database transaction.
    A later rollback of an enclosing transaction may still
    leave an orphaned file.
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

        if not uploaded_file:
            raise ValidationError(
                "Please select a file."
            )

        validate_workspace_file(uploaded_file)

        original_filename = Path(
            uploaded_file.name
        ).name[:255]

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

        try:
            resource.save()

        except Exception:
            _cleanup_failed_upload(resource)
            raise

        return resource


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

    Only authorized members of writable projects may
    add links.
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
    - Database deletion happens inside a transaction.
    - Physical file deletion is scheduled after commit.

    If file deletion fails after commit, an orphaned file
    may remain and require maintenance cleanup.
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

        file_name = None
        storage = None

        if (
            resource.resource_type
            == WorkspaceResource.ResourceType.FILE
            and resource.file
        ):
            file_name = resource.file.name
            storage = resource.file.storage

        resource.delete()

        if file_name and storage:

            def delete_stored_file():
                storage.delete(file_name)

            transaction.on_commit(
                delete_stored_file
            )
