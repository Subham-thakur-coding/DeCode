
from django.urls import path

from . import views
from .github_views import project_github_dashboard

app_name = "projects"

urlpatterns = [
    path("", views.project_directory, name="directory"),
    path("mine/", views.my_projects, name="mine"),
    path("create/", views.project_create, name="create"),

    path(
        "applications/<int:pk>/accept/",
        views.application_accept,
        name="application_accept",
    ),
    path(
        "applications/<int:pk>/reject/",
        views.application_reject,
        name="application_reject",
    ),
    path(
        "applications/<int:pk>/withdraw/",
        views.application_withdraw,
        name="application_withdraw",
    ),

    path("<slug:slug>/", views.project_detail, name="detail"),
    path("<slug:slug>/edit/", views.project_edit, name="edit"),

    path(
        "<slug:slug>/github/",
        project_github_dashboard,
        name="github_dashboard",
    ),

    path(
        "<slug:slug>/roles/create/",
        views.project_role_create,
        name="role_create",
    ),
    path(
        "<slug:slug>/publish/",
        views.project_publish,
        name="publish",
    ),
    path(
        "<slug:slug>/start/",
        views.project_start,
        name="start",
    ),
    path(
        "<slug:slug>/complete/",
        views.project_complete,
        name="complete",
    ),
    path(
        "<slug:slug>/cancel/",
        views.project_cancel,
        name="cancel",
    ),
    path(
        "<slug:slug>/apply/<int:role_id>/",
        views.project_apply,
        name="apply",
    ),
    path(
        "<slug:slug>/applications/",
        views.project_applications,
        name="applications",
    ),
]
