
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from ..forms import (
    WorkspaceFileResourceForm,
    WorkspaceLinkResourceForm,
)
from ..permissions import require_workspace_access, require_workspace_writable
from ..services.resources import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
    get_project_resources,
)
from projects.models import Project

from ..models import WorkspaceResource
from ..resource_services import get_project_resource


@login_required
@require_GET
def download_workspace_resource(request, slug, resource_id):
    """
    Download a private workspace file.

    Access rules:
    - Authentication is required.
    - Only the project owner and accepted members can download.
    - Resources must belong to the requested project.
    - Completed projects remain readable.
    - External links cannot be downloaded as files.
    """

    project = get_object_or_404(
        Project,
        slug=slug,
    )

    resource = get_project_resource(
        project=project,
        user=request.user,
        resource_id=resource_id,
    )

    if resource.resource_type != WorkspaceResource.ResourceType.FILE:
        raise Http404("This resource is not a downloadable file.")

    if not resource.file or not resource.file.name:
        raise Http404("The requested file is unavailable.")

    try:
        file_handle = resource.file.storage.open(
            resource.file.name,
            mode="rb",
        )
    except (FileNotFoundError, OSError):
        raise Http404("The requested file is unavailable.")

    filename = Path(
        resource.original_filename or resource.file.name
    ).name

    response = FileResponse(
        file_handle,
        as_attachment=True,
        filename=filename,
        content_type="application/octet-stream",
    )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox"

    return response


# ==========================================================
# WORKSPACE RESOURCE LIST
# ==========================================================


@login_required
def workspace_resource_list(request, slug):
    project = get_object_or_404(Project, slug=slug)

    access = require_workspace_access(
        project=project,
        user=request.user,
    )

    resources = get_project_resources(
        project=project,
        user=request.user,
    )

    return render(
        request,
        "workspace/resource_list.html",
        {
            "project": project,
            "resources": resources,
            **access,
        },
    )


# ==========================================================
# UPLOAD FILE RESOURCE
# ==========================================================


@login_required
def workspace_resource_upload(request, slug):
    project = get_object_or_404(Project, slug=slug)

    require_workspace_writable(
        project=project,
        user=request.user,
    )

    if request.method == "POST":
        form = WorkspaceFileResourceForm(
            request.POST,
            request.FILES,
        )

        if form.is_valid():
            create_file_resource(
                project=project,
                user=request.user,
                **form.cleaned_data,
            )

            messages.success(
                request,
                "File uploaded successfully.",
            )

            return redirect(
                "workspace:resource_list",
                slug=project.slug,
            )
    else:
        form = WorkspaceFileResourceForm()

    return render(
        request,
        "workspace/resource_form.html",
        {
            "project": project,
            "form": form,
            "form_title": "Upload File",
            "submit_label": "Upload File",
            "is_file_upload": True,
        },
    )


# ==========================================================
# ADD EXTERNAL LINK RESOURCE
# ==========================================================


@login_required
def workspace_resource_add_link(request, slug):
    project = get_object_or_404(Project, slug=slug)

    require_workspace_writable(
        project=project,
        user=request.user,
    )

    if request.method == "POST":
        form = WorkspaceLinkResourceForm(request.POST)

        if form.is_valid():
            create_link_resource(
                project=project,
                user=request.user,
                **form.cleaned_data,
            )

            messages.success(
                request,
                "Link added successfully.",
            )

            return redirect(
                "workspace:resource_list",
                slug=project.slug,
            )
    else:
        form = WorkspaceLinkResourceForm()

    return render(
        request,
        "workspace/resource_form.html",
        {
            "project": project,
            "form": form,
            "form_title": "Add Resource Link",
            "submit_label": "Add Link",
            "is_file_upload": False,
        },
    )


# ==========================================================
# DELETE RESOURCE
# ==========================================================


@login_required
@require_POST
def workspace_resource_delete(request, slug, resource_id):
    project = get_object_or_404(Project, slug=slug)

    delete_project_resource(
        project=project,
        user=request.user,
        resource_id=resource_id,
    )

    messages.success(
        request,
        "Resource deleted successfully.",
    )

    return redirect(
        "workspace:resource_list",
        slug=project.slug,
    )
