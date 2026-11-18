
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    ProjectApplicationForm,
    ProjectForm,
    ProjectRoleForm,
)
from .models import (
    Project,
    ProjectApplication,
    ProjectRole,
)
from .services import (
    accept_application,
    apply_to_project,
    cancel_project,
    complete_project,
    create_project,
    create_project_role,
    publish_project,
    reject_application,
    require_project_owner,
    start_project,
    update_project,
    withdraw_application,
)


def show_error(request, error):
    if hasattr(error, "messages"):
        for message in error.messages:
            messages.error(request, message)
    else:
        messages.error(request, str(error))


def project_directory(request):
    query = request.GET.get("q", "").strip()

    projects = (
        Project.objects.filter(
            is_public=True,
        )
        .exclude(
            status__in=[
                Project.Status.DRAFT,
                Project.Status.CANCELLED,
            ]
        )
        .select_related("owner")
        .prefetch_related("required_skills", "roles")
        .order_by("-created_at")
    )

    if query:
        projects = projects.filter(
            Q(title__icontains=query)
            | Q(summary__icontains=query)
            | Q(description__icontains=query)
        ).distinct()

    page_obj = Paginator(projects, 12).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "projects/project_directory.html",
        {
            "page_obj": page_obj,
            "query": query,
        },
    )


@login_required
def my_projects(request):
    projects = (
        Project.objects.filter(
            Q(owner=request.user)
            | Q(memberships__user=request.user)
        )
        .distinct()
        .order_by("-updated_at")
    )

    return render(
        request,
        "projects/my_projects.html",
        {
            "projects": projects,
        },
    )


def project_detail(request, slug):
    project = get_object_or_404(
        Project.objects.select_related("owner").prefetch_related(
            "roles",
            "required_skills",
            "memberships__user",
        ),
        slug=slug,
    )

    is_owner = (
        request.user.is_authenticated
        and project.owner_id == request.user.pk
    )

    is_member = False

    if request.user.is_authenticated:
        is_member = project.memberships.filter(
            user=request.user
        ).exists()

    # Draft and cancelled projects remain owner-only.
    if (
        project.status in [
            Project.Status.DRAFT,
            Project.Status.CANCELLED,
        ]
        and not is_owner
    ):
        raise Http404("Project not found.")

    # Private active/completed projects are accessible
    # only to their owner and accepted team members.
    if (
        not project.is_public
        and not is_owner
        and not is_member
    ):
        raise Http404("Project not found.")

    pending_application = None

    if request.user.is_authenticated and not is_owner:
        pending_application = (
            ProjectApplication.objects.filter(
                project=project,
                applicant=request.user,
                status=ProjectApplication.Status.PENDING,
            ).first()
        )

    return render(
        request,
        "projects/project_detail.html",
        {
            "project": project,
            "is_owner": is_owner,
            "is_member": is_member,
            "pending_application": pending_application,
        },
    )


@login_required
def project_create(request):
    if request.method == "POST":
        form = ProjectForm(request.POST)

        if form.is_valid():
            try:
                project = create_project(
                    owner=request.user,
                    **form.cleaned_data,
                )
            except ValidationError as error:
                show_error(request, error)
            else:
                messages.success(
                    request,
                    "Project created successfully. Add a role before publishing.",
                )
                return redirect(
                    "projects:detail",
                    slug=project.slug,
                )
    else:
        form = ProjectForm()

    return render(
        request,
        "projects/project_form.html",
        {
            "form": form,
            "page_title": "Create a project",
            "submit_label": "Create project",
        },
    )


@login_required
def project_edit(request, slug):
    project = get_object_or_404(Project, slug=slug)

    require_project_owner(project, request.user)

    if request.method == "POST":
        form = ProjectForm(request.POST, instance=project)

        if form.is_valid():
            try:
                updated = update_project(
                    project=project,
                    user=request.user,
                    **form.cleaned_data,
                )
            except ValidationError as error:
                show_error(request, error)
            else:
                messages.success(request, "Project updated.")
                return redirect(
                    "projects:detail",
                    slug=updated.slug,
                )
    else:
        form = ProjectForm(instance=project)

    return render(
        request,
        "projects/project_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "Edit project",
            "submit_label": "Save changes",
        },
    )


@login_required
def project_role_create(request, slug):
    project = get_object_or_404(Project, slug=slug)

    require_project_owner(project, request.user)

    if request.method == "POST":
        form = ProjectRoleForm(request.POST)

        if form.is_valid():
            try:
                create_project_role(
                    project=project,
                    user=request.user,
                    **form.cleaned_data,
                )
            except ValidationError as error:
                show_error(request, error)
            else:
                messages.success(
                    request,
                    "Recruitment role added successfully.",
                )
                return redirect(
                    "projects:detail",
                    slug=project.slug,
                )
    else:
        form = ProjectRoleForm()

    return render(
        request,
        "projects/project_role_form.html",
        {
            "form": form,
            "project": project,
        },
    )


@login_required
@require_POST
def project_publish(request, slug):
    project = get_object_or_404(Project, slug=slug)

    try:
        publish_project(project=project, user=request.user)
        messages.success(request, "Project published.")
    except ValidationError as error:
        show_error(request, error)

    return redirect("projects:detail", slug=slug)


@login_required
@require_POST
def project_start(request, slug):
    project = get_object_or_404(Project, slug=slug)

    try:
        start_project(project=project, user=request.user)
        messages.success(request, "Project started.")
    except ValidationError as error:
        show_error(request, error)

    return redirect("projects:detail", slug=slug)


@login_required
@require_POST
def project_complete(request, slug):
    project = get_object_or_404(Project, slug=slug)

    try:
        complete_project(project=project, user=request.user)
        messages.success(request, "Project completed.")
    except ValidationError as error:
        show_error(request, error)

    return redirect("projects:detail", slug=slug)


@login_required
@require_POST
def project_cancel(request, slug):
    project = get_object_or_404(Project, slug=slug)

    try:
        cancel_project(project=project, user=request.user)
        messages.success(request, "Project cancelled.")
    except ValidationError as error:
        show_error(request, error)

    return redirect("projects:detail", slug=slug)


@login_required
def project_apply(request, slug, role_id):
    project = get_object_or_404(Project, slug=slug)

    role = get_object_or_404(
        ProjectRole,
        pk=role_id,
        project=project,
    )

    if request.method == "POST":
        form = ProjectApplicationForm(request.POST)

        if form.is_valid():
            try:
                apply_to_project(
                    project=project,
                    applicant=request.user,
                    role=role,
                    message=form.cleaned_data["message"],
                )
            except ValidationError as error:
                show_error(request, error)
            else:
                messages.success(
                    request,
                    "Application submitted successfully.",
                )
                return redirect(
                    "projects:detail",
                    slug=project.slug,
                )
    else:
        form = ProjectApplicationForm()

    return render(
        request,
        "projects/project_apply.html",
        {
            "project": project,
            "role": role,
            "form": form,
        },
    )


@login_required
def project_applications(request, slug):
    project = get_object_or_404(Project, slug=slug)

    require_project_owner(project, request.user)

    applications = (
        ProjectApplication.objects.filter(project=project)
        .select_related("applicant", "role")
        .order_by("-created_at")
    )

    return render(
        request,
        "projects/project_applications.html",
        {
            "project": project,
            "applications": applications,
        },
    )


@login_required
@require_POST
def application_accept(request, pk):
    application = get_object_or_404(
        ProjectApplication,
        pk=pk,
    )

    require_project_owner(application.project, request.user)

    try:
        accept_application(
            application=application,
            reviewer=request.user,
        )
        messages.success(request, "Application accepted.")
    except ValidationError as error:
        show_error(request, error)

    return redirect(
        "projects:applications",
        slug=application.project.slug,
    )


@login_required
@require_POST
def application_reject(request, pk):
    application = get_object_or_404(
        ProjectApplication,
        pk=pk,
    )

    require_project_owner(application.project, request.user)

    try:
        reject_application(
            application=application,
            reviewer=request.user,
        )
        messages.success(request, "Application rejected.")
    except ValidationError as error:
        show_error(request, error)

    return redirect(
        "projects:applications",
        slug=application.project.slug,
    )


@login_required
@require_POST
def application_withdraw(request, pk):
    application = get_object_or_404(
        ProjectApplication,
        pk=pk,
        applicant=request.user,
    )

    try:
        withdraw_application(
            application=application,
            applicant=request.user,
        )
        messages.success(request, "Application withdrawn.")
    except ValidationError as error:
        show_error(request, error)

    return redirect(
        "projects:detail",
        slug=application.project.slug,
    )
