
from django.urls import path

from . import views
from . import resource_views


app_name = "workspace"


urlpatterns = [
    # ======================================================
    # WORKSPACE DASHBOARD
    # ======================================================

    path(
        "<slug:slug>/",
        views.workspace_dashboard,
        name="dashboard",
    ),

    # ======================================================
    # KANBAN BOARD
    # ======================================================

    path(
        "<slug:slug>/board/",
        views.kanban_board,
        name="kanban_board",
    ),

    # ======================================================
    # TASK MANAGEMENT
    # ======================================================

    path(
        "<slug:slug>/tasks/create/",
        views.task_create,
        name="task_create",
    ),

    path(
        "<slug:slug>/tasks/<int:task_id>/edit/",
        views.task_edit,
        name="task_edit",
    ),

    path(
        "<slug:slug>/tasks/<int:task_id>/status/",
        views.task_change_status,
        name="task_change_status",
    ),

    path(
        "<slug:slug>/tasks/<int:task_id>/delete/",
        views.task_delete,
        name="task_delete",
    ),

    path(
        "<slug:slug>/tasks/<int:task_id>/status-json/",
        views.task_status_json,
        name="task_status_json",
    ),

    # ======================================================
    # PROJECT ACTIVITY TIMELINE
    # ======================================================

    path(
        "<slug:slug>/activity/",
        views.activity_timeline,
        name="activity_timeline",
    ),

    # ======================================================
    # PRIVATE WORKSPACE RESOURCES
    # ======================================================

    path(
        "<slug:slug>/resources/<int:resource_id>/download/",
        resource_views.download_workspace_resource,
        name="resource_download",
    ),
]
