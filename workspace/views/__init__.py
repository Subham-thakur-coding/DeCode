import json

from django.http import JsonResponse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import (
    get_object_or_404,
    redirect,
    render,
)
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator

from ..services import get_project_activities
from projects.models import Project

from ..forms import ProjectTaskForm, ProjectTaskStatusForm
from ..models import ProjectTask
from ..permissions import (
    require_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)
from ..services import (
    create_task,
    delete_task,
    get_project_tasks,
    update_task,
    update_task_status,
)


def get_workspace_project(slug):
    return get_object_or_404(
        Project.objects.select_related("owner").prefetch_related(
            "memberships__user",
            "memberships__project_role",
        ),
        slug=slug,
    )


def get_workspace_task(project, task_id):
    return get_object_or_404(
        ProjectTask.objects.select_related(
            "project",
            "assigned_to",
            "created_by",
        ),
        pk=task_id,
        project=project,
    )


@login_required
def workspace_dashboard(request, slug):
    project = get_workspace_project(slug)

    access = require_workspace_access(
        project=project,
        user=request.user,
    )

    members = project.memberships.select_related(
        "user",
        "project_role",
    ).order_by("joined_at")

    tasks = get_project_tasks(
        project=project,
        user=request.user,
    )

    task_counts = {
        "total": tasks.count(),
        "todo": tasks.filter(
            status=ProjectTask.Status.TODO
        ).count(),
        "in_progress": tasks.filter(
            status=ProjectTask.Status.IN_PROGRESS
        ).count(),
        "in_review": tasks.filter(
            status=ProjectTask.Status.IN_REVIEW
        ).count(),
        "done": tasks.filter(
            status=ProjectTask.Status.DONE
        ).count(),
    }

    return render(
        request,
        "workspace/dashboard.html",
        {
            "project": project,
            "members": members,
            "tasks": tasks,
            "task_counts": task_counts,
            **access,
        },
    )


@login_required
def task_create(request, slug):
    project = get_workspace_project(slug)

    require_workspace_owner(
        project=project,
        user=request.user,
    )

    if request.method == "POST":
        form = ProjectTaskForm(
            request.POST,
            project=project,
        )

        if form.is_valid():
            create_task(
                project=project,
                user=request.user,
                **form.cleaned_data,
            )

            messages.success(
                request,
                "Task created successfully.",
            )

            return redirect(
                "workspace:dashboard",
                slug=project.slug,
            )
    else:
        form = ProjectTaskForm(project=project)

    return render(
        request,
        "workspace/task_form.html",
        {
            "project": project,
            "form": form,
            "form_title": "Create Task",
            "submit_label": "Create Task",
            "is_edit": False,
        },
    )


@login_required
def task_edit(request, slug, task_id):
    project = get_workspace_project(slug)

    require_workspace_owner(
        project=project,
        user=request.user,
    )

    task = get_workspace_task(
        project=project,
        task_id=task_id,
    )

    if request.method == "POST":
        form = ProjectTaskForm(
            request.POST,
            instance=task,
            project=project,
        )

        if form.is_valid():
            update_task(
                task=task,
                user=request.user,
                **form.cleaned_data,
            )

            messages.success(
                request,
                "Task updated successfully.",
            )

            return redirect(
                "workspace:dashboard",
                slug=project.slug,
            )
    else:
        form = ProjectTaskForm(
            instance=task,
            project=project,
        )

    return render(
        request,
        "workspace/task_form.html",
        {
            "project": project,
            "task": task,
            "form": form,
            "form_title": "Edit Task",
            "submit_label": "Save Changes",
            "is_edit": True,
        },
    )


@login_required
@require_POST
def task_change_status(request, slug, task_id):
    project = get_workspace_project(slug)

    access = require_workspace_writable(
        project=project,
        user=request.user,
    )

    task = get_workspace_task(
        project=project,
        task_id=task_id,
    )

    if (
        not access["is_owner"]
        and task.assigned_to_id != request.user.pk
    ):
        raise PermissionDenied(
            "You can only update tasks assigned to you."
        )

    form = ProjectTaskStatusForm(request.POST)

    if not form.is_valid():
        messages.error(
            request,
            "Please select a valid task status.",
        )
        return redirect(
            "workspace:dashboard",
            slug=project.slug,
        )

    update_task_status(
        task=task,
        user=request.user,
        status=form.cleaned_data["status"],
    )

    messages.success(
        request,
        "Task status updated successfully.",
    )

    return redirect(
        "workspace:dashboard",
        slug=project.slug,
    )


@login_required
def task_delete(request, slug, task_id):
    project = get_workspace_project(slug)

    require_workspace_owner(
        project=project,
        user=request.user,
    )

    task = get_workspace_task(
        project=project,
        task_id=task_id,
    )

    if request.method == "POST":
        delete_task(
            task=task,
            user=request.user,
        )

        messages.success(
            request,
            "Task deleted successfully.",
        )

        return redirect(
            "workspace:dashboard",
            slug=project.slug,
        )

    return render(
        request,
        "workspace/task_confirm_delete.html",
        {
            "project": project,
            "task": task,
        },
    )


@login_required
def kanban_board(request, slug):
    """
    Display the project task Kanban board.

    Only the owner and accepted project members
    can access the board. Completed projects are
    accessible in read-only mode.
    """
    project = get_workspace_project(slug)

    access = require_workspace_access(
        project=project,
        user=request.user,
    )

    tasks = list(
        get_project_tasks(
            project=project,
            user=request.user,
        )
    )

    status_groups = {
        ProjectTask.Status.TODO: [],
        ProjectTask.Status.IN_PROGRESS: [],
        ProjectTask.Status.IN_REVIEW: [],
        ProjectTask.Status.DONE: [],
    }

    for task in tasks:
        if task.status in status_groups:
            status_groups[task.status].append(task)

    lanes = [
        {
            "title": "To Do",
            "heading_class": "text-slate-200",
            "tasks": status_groups[ProjectTask.Status.TODO],
        },
        {
            "title": "In Progress",
            "heading_class": "text-blue-300",
            "tasks": status_groups[
                ProjectTask.Status.IN_PROGRESS
            ],
        },
        {
            "title": "In Review",
            "heading_class": "text-violet-300",
            "tasks": status_groups[
                ProjectTask.Status.IN_REVIEW
            ],
        },
        {
            "title": "Done",
            "heading_class": "text-emerald-300",
            "tasks": status_groups[ProjectTask.Status.DONE],
        },
    ]

    task_counts = {
        "total": len(tasks),
        "done": len(
            status_groups[ProjectTask.Status.DONE]
        ),
    }

    return render(
        request,
        "workspace/kanban.html",
        {
            "project": project,
            "lanes": lanes,
            "task_counts": task_counts,
            **access,
        },
    )


@login_required
@require_POST
def task_status_json(request, slug, task_id):
    """
    Update a task status from the Kanban drag-and-drop UI.

    Uses the existing task service to enforce:
    - Owner can update any task
    - Members can update only their assigned tasks
    - Completed projects are read-only
    - Tasks cannot be updated across projects
    """
    project = get_workspace_project(slug)

    # Check workspace access before looking up the task.
    require_workspace_writable(
        project=project,
        user=request.user,
    )

    task = get_workspace_task(
        project=project,
        task_id=task_id,
    )

    if not request.content_type.startswith("application/json"):
        return JsonResponse(
            {
                "ok": False,
                "error": "Expected a JSON request.",
            },
            status=415,
        )

    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse(
            {
                "ok": False,
                "error": "Invalid JSON.",
            },
            status=400,
        )

    if not isinstance(payload, dict):
        return JsonResponse(
            {
                "ok": False,
                "error": "Expected a JSON object.",
            },
            status=400,
        )

    form = ProjectTaskStatusForm(payload)

    if not form.is_valid():
        return JsonResponse(
            {
                "ok": False,
                "error": "Invalid task status.",
            },
            status=400,
        )

    # This service performs its own permission checks
    # inside a database transaction.
    updated_task = update_task_status(
        task=task,
        user=request.user,
        status=form.cleaned_data["status"],
    )

    return JsonResponse(
        {
            "ok": True,
            "task_id": updated_task.pk,
            "status": updated_task.status,
        }
    )


@login_required
def activity_timeline(request, slug):
    """
    Paginated activity history for authorized
    project workspace members.
    """
    project = get_workspace_project(slug)

    access = require_workspace_access(
        project=project,
        user=request.user,
    )

    activities = get_project_activities(
        project=project,
        user=request.user,
    )

    paginator = Paginator(activities, 20)
    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "workspace/activity_timeline.html",
        {
            "project": project,
            "page_obj": page_obj,
            "activities": page_obj.object_list,
            **access,
        },
    )
