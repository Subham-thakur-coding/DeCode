
from django.core.exceptions import PermissionDenied

from moderation.models import AccountRestriction
from moderation.restriction_services import require_feature_access
from projects.models import Project, ProjectMembership


ACTIVE_WORKSPACE_STATUSES = (
    Project.Status.RECRUITING,
    Project.Status.IN_PROGRESS,
)

READ_ONLY_WORKSPACE_STATUSES = (
    Project.Status.COMPLETED,
)


def get_workspace_access(project, user):
    """
    Return workspace permissions for the given user.

    The project owner and accepted project members
    may access active workspaces.

    Completed workspaces are read-only.
    Draft and cancelled workspaces are unavailable.

    Account restrictions do not remove read access.
    """

    if (
        not user
        or not user.is_authenticated
        or not user.is_active
    ):
        raise PermissionDenied(
            "An active account is required."
        )

    if project.status not in (
        *ACTIVE_WORKSPACE_STATUSES,
        *READ_ONLY_WORKSPACE_STATUSES,
    ):
        raise PermissionDenied(
            "This project does not have an available workspace."
        )

    is_owner = project.owner_id == user.pk

    is_member = ProjectMembership.objects.filter(
        project=project,
        user=user,
    ).exists()

    if not is_owner and not is_member:
        raise PermissionDenied(
            "You are not a member of this project."
        )

    is_read_only = (
        project.status in READ_ONLY_WORKSPACE_STATUSES
    )

    return {
        "is_owner": is_owner,
        "is_member": is_member,
        "is_read_only": is_read_only,
        "can_manage_tasks": is_owner and not is_read_only,
        "can_update_tasks": not is_read_only,
    }


def require_workspace_access(project, user):
    """
    Require access to the project workspace.

    Read access remains available to restricted users
    who otherwise have permission to view the workspace.
    """
    return get_workspace_access(project, user)


def require_workspace_write_access(user):
    """
    Block workspace writes for accounts with active
    PROJECTS or PLATFORM restrictions.
    """
    if (
        not user
        or not user.is_authenticated
        or not user.is_active
    ):
        raise PermissionDenied(
            "An active account is required."
        )

    require_feature_access(
        user,
        AccountRestriction.RestrictionType.PROJECTS,
    )


def require_workspace_owner(project, user):
    """
    Require owner access to an active workspace,
    including moderation restriction enforcement.
    """
    access = get_workspace_access(project, user)

    if not access["can_manage_tasks"]:
        raise PermissionDenied(
            "Only the project owner can manage tasks."
        )

    require_workspace_write_access(user)

    return access


def require_workspace_writable(project, user):
    """
    Require membership in a writable workspace,
    including moderation restriction enforcement.
    """
    access = get_workspace_access(project, user)

    if access["is_read_only"]:
        raise PermissionDenied(
            "Completed project workspaces are read-only."
        )

    require_workspace_write_access(user)

    return access
