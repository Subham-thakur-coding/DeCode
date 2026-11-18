from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from notifications.models import Notification
from notifications.services import create_notification
from projects.models import Project, ProjectMembership

from ..models import ProjectActivity, ProjectTask
from ..permissions import (
    require_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)


User = get_user_model()


# ==========================================================
# PROJECT LOCKING AND VALIDATION
# ==========================================================


def _get_locked_project(project):
    """Lock and refresh the project before checking permissions."""
    return Project.objects.select_for_update().get(pk=project.pk)


def _validate_assignee(project, assigned_to):
    """Only active accepted project members can be assigned."""
    if assigned_to is None:
        return

    if not assigned_to.is_active:
        raise ValidationError({
            "assigned_to": "The assigned user must have an active account."
        })

    if not ProjectMembership.objects.filter(
        project=project,
        user=assigned_to,
    ).exists():
        raise ValidationError({
            "assigned_to": "The assigned user is not a project team member."
        })


# ==========================================================
# ACTIVITY LOGGING AND NOTIFICATION HELPERS
# ==========================================================


def _record_activity(*, project, actor, action, task, details=None):
    """Record activity in the caller's transaction, retaining task snapshots."""
    return ProjectActivity.objects.create(
        project=project,
        actor=actor,
        task=task,
        task_id_snapshot=task.pk,
        task_title=task.title,
        action=action,
        details=details or {},
    )


def _schedule_workspace_notification(*, activity, recipient_id, actor_id, title, message):
    """Create one notification after commit, if recipient still has access."""
    if recipient_id is None or recipient_id == actor_id:
        return

    project_id = activity.project_id
    activity_id = activity.pk
    event_key = f"workspace:activity:{activity_id}:recipient:{recipient_id}"

    def notify():
        recipient = User.objects.filter(pk=recipient_id, is_active=True).first()
        actor = User.objects.filter(pk=actor_id, is_active=True).first()
        project = Project.objects.filter(pk=project_id).first()

        if recipient is None or actor is None or project is None:
            return

        try:
            require_workspace_access(project, recipient)
        except PermissionDenied:
            return

        create_notification(
            recipient=recipient,
            actor=actor,
            notification_type=Notification.Type.WORKSPACE_ACTIVITY,
            title=title,
            message=message,
            target_url=reverse("workspace:dashboard", kwargs={"slug": project.slug}),
            event_key=event_key,
        )

    transaction.on_commit(notify)


# ==========================================================
# CREATE TASK
# ==========================================================


@transaction.atomic
def create_task(
    *,
    project,
    user,
    title,
    description="",
    priority=ProjectTask.Priority.MEDIUM,
    assigned_to=None,
    due_date=None,
):
    """Only the project owner can create tasks."""
    locked_project = _get_locked_project(project)
    require_workspace_owner(locked_project, user)
    _validate_assignee(locked_project, assigned_to)

    task = ProjectTask(
        project=locked_project,
        created_by=user,
        title=title,
        description=description,
        priority=priority,
        assigned_to=assigned_to,
        due_date=due_date,
    )
    task.save()

    _record_activity(
        project=locked_project,
        actor=user,
        action=ProjectActivity.Action.TASK_CREATED,
        task=task,
        details={
            "priority": task.priority,
            "assigned_to_id": task.assigned_to_id,
        },
    )

    if task.assigned_to_id is not None:
        activity = _record_activity(
            project=locked_project,
            actor=user,
            action=ProjectActivity.Action.TASK_ASSIGNED,
            task=task,
            details={
                "old_assignee_id": None,
                "new_assignee_id": task.assigned_to_id,
            },
        )
        _schedule_workspace_notification(
            activity=activity,
            recipient_id=task.assigned_to_id,
            actor_id=user.pk,
            title="Task assigned to you",
            message=f'You were assigned "{task.title}" in {locked_project.title}.',
        )

    return task


# ==========================================================
# UPDATE TASK DETAILS
# ==========================================================


@transaction.atomic
def update_task(
    *,
    task,
    user,
    title,
    description,
    priority,
    assigned_to,
    due_date,
):
    """Only the project owner can edit task details or assignments."""
    locked_project = _get_locked_project(task.project)
    require_workspace_owner(locked_project, user)

    locked_task = ProjectTask.objects.select_for_update().get(
        pk=task.pk,
        project=locked_project,
    )

    _validate_assignee(locked_project, assigned_to)

    old_title = locked_task.title
    old_description = locked_task.description
    old_priority = locked_task.priority
    old_assignee_id = locked_task.assigned_to_id
    old_due_date = locked_task.due_date

    new_assignee_id = assigned_to.pk if assigned_to is not None else None

    details_changed = (
        old_title != title
        or old_description != description
        or old_priority != priority
        or old_due_date != due_date
    )
    assignment_changed = old_assignee_id != new_assignee_id

    if not details_changed and not assignment_changed:
        return locked_task

    locked_task.title = title
    locked_task.description = description
    locked_task.priority = priority
    locked_task.assigned_to = assigned_to
    locked_task.due_date = due_date
    locked_task.save()

    if details_changed:
        changed_fields = []
        if old_title != title:
            changed_fields.append("title")
        if old_description != description:
            changed_fields.append("description")
        if old_priority != priority:
            changed_fields.append("priority")
        if old_due_date != due_date:
            changed_fields.append("due_date")

        _record_activity(
            project=locked_project,
            actor=user,
            action=ProjectActivity.Action.TASK_UPDATED,
            task=locked_task,
            details={
                "changed_fields": changed_fields,
                "old_title": old_title,
                "new_title": title,
                "old_priority": old_priority,
                "new_priority": priority,
            },
        )

    if assignment_changed:
        activity = _record_activity(
            project=locked_project,
            actor=user,
            action=ProjectActivity.Action.TASK_ASSIGNED,
            task=locked_task,
            details={
                "old_assignee_id": old_assignee_id,
                "new_assignee_id": new_assignee_id,
            },
        )
        _schedule_workspace_notification(
            activity=activity,
            recipient_id=new_assignee_id,
            actor_id=user.pk,
            title="Task assigned to you",
            message=f'You were assigned "{locked_task.title}" in {locked_project.title}.',
        )

    return locked_task


# ==========================================================
# UPDATE TASK STATUS
# ==========================================================


@transaction.atomic
def update_task_status(*, task, user, status):
    """Owner can change any status; members can change assigned tasks only."""
    locked_project = _get_locked_project(task.project)
    access = require_workspace_writable(locked_project, user)

    locked_task = ProjectTask.objects.select_for_update().get(
        pk=task.pk,
        project=locked_project,
    )

    if not access["is_owner"] and locked_task.assigned_to_id != user.pk:
        raise PermissionDenied("You can only update tasks assigned to you.")

    if status not in ProjectTask.Status.values:
        raise ValidationError({"status": "Invalid task status."})

    old_status = locked_task.status
    if old_status == status:
        return locked_task

    locked_task.status = status
    if status == ProjectTask.Status.DONE:
        if locked_task.completed_at is None:
            locked_task.completed_at = timezone.now()
    else:
        locked_task.completed_at = None

    locked_task.save()

    if status == ProjectTask.Status.DONE:
        action = ProjectActivity.Action.TASK_COMPLETED
    elif old_status == ProjectTask.Status.DONE:
        action = ProjectActivity.Action.TASK_REOPENED
    else:
        action = ProjectActivity.Action.TASK_STATUS_CHANGED

    activity = _record_activity(
        project=locked_project,
        actor=user,
        action=action,
        task=locked_task,
        details={
            "old_status": old_status,
            "new_status": status,
        },
    )

    if action == ProjectActivity.Action.TASK_COMPLETED:
        _schedule_workspace_notification(
            activity=activity,
            recipient_id=locked_project.owner_id,
            actor_id=user.pk,
            title="Workspace task completed",
            message=f'"{locked_task.title}" was completed in {locked_project.title}.',
        )
    elif action == ProjectActivity.Action.TASK_REOPENED:
        _schedule_workspace_notification(
            activity=activity,
            recipient_id=locked_task.assigned_to_id,
            actor_id=user.pk,
            title="Workspace task reopened",
            message=f'"{locked_task.title}" was reopened in {locked_project.title}.',
        )

    return locked_task


# ==========================================================
# DELETE TASK
# ==========================================================


@transaction.atomic
def delete_task(*, task, user):
    """Only the project owner can delete tasks; activity is retained."""
    locked_project = _get_locked_project(task.project)
    require_workspace_owner(locked_project, user)

    locked_task = ProjectTask.objects.select_for_update().get(
        pk=task.pk,
        project=locked_project,
    )

    _record_activity(
        project=locked_project,
        actor=user,
        action=ProjectActivity.Action.TASK_DELETED,
        task=locked_task,
        details={
            "deleted_task_id": locked_task.pk,
            "deleted_task_title": locked_task.title,
        },
    )
    locked_task.delete()


# ==========================================================
# READ WORKSPACE TASKS
# ==========================================================


def get_project_tasks(*, project, user):
    """Owner and accepted members can view workspace tasks."""
    require_workspace_access(project, user)
    return (
        ProjectTask.objects.filter(project=project)
        .select_related("assigned_to", "created_by")
        .order_by("due_date", "-created_at")
    )


# ==========================================================
# READ PROJECT ACTIVITIES
# ==========================================================


def get_project_activities(*, project, user):
    """Authorized members can view the persistent activity timeline."""
    require_workspace_access(project, user)
    return (
        ProjectActivity.objects.filter(project=project)
        .select_related("actor", "task")
        .order_by("-created_at", "-id")
    )
