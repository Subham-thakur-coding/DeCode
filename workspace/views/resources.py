
"""
DeCode workspace resource views.

Private workspace files are delivered only through
authenticated and authorized Django endpoints.

Temporary storage failures return HTTP 503 without
exposing internal storage information.
"""

import logging
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import (
    FileResponse,
    Http404,
    HttpResponse,
)
from django.shortcuts import (
    get_object_or_404,
    redirect,
    render,
)
from django.views.decorators.http import (
    require_GET,
    require_POST,
)

from config.appwrite_client import AppwriteAPIError
from projects.models import Project
from security.enforcement import UploadRejectedError
from security.incident_handlers import handle_upload_rejection
from security.incidents import UploadIncidentSource

from ..forms import (
    WorkspaceFileResourceForm,
    WorkspaceLinkResourceForm,
)
from ..models import WorkspaceResource
from ..permissions import (
    require_workspace_access,
    require_workspace_writable,
)
from ..resource_services import get_project_resource
from ..services.resources import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
    get_project_resources,
)


logger = logging.getLogger(__name__)


def storage_unavailable_response():
    """
    Return a safe response for temporary storage failures.
    """

    response = HttpResponse(
        "Workspace file temporarily unavailable.",
        status=503,
        content_type="text/plain; charset=utf-8",
    )

    response["Cache-Control"] = "private, no-store"
    response["Retry-After"] = "60"
    response["X-Content-Type-Options"] = "nosniff"

    return response


@login_required
@require_GET
def download_workspace_resource(request, slug, resource_id):
    """
    Download a private workspace resource.

    Rules:
    - Authentication is required.
    - Only the owner and accepted project members may download.
    - Resources must belong to the requested project.
    - Completed projects remain readable.
    - External links cannot be downloaded as files.
    - Missing files return 404.
    - Storage failures return 503.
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
        raise Http404(
            "This resource is not a downloadable file."
        )

    if not resource.file or not resource.file.name:
        raise Http404(
            "The requested file is unavailable."
        )

    try:
        file_handle = resource.file.storage.open(
            resource.file.name,
            mode="rb",
        )

    except FileNotFoundError as exc:
        raise Http404(
            "The requested file is unavailable."
        ) from exc

    except AppwriteAPIError:
        logger.exception(
            "Appwrite workspace download failed "
            "for resource %s.",
            resource.pk,
        )

        return storage_unavailable_response()

    except OSError:
        logger.exception(
            "Workspace storage read failed "
            "for resource %s.",
            resource.pk,
        )

        return storage_unavailable_response()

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
    project = get_object_or_404(
        Project,
        slug=slug,
    )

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
    project = get_object_or_404(
        Project,
        slug=slug,
    )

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
            try:
                create_file_resource(
                    project=project,
                    user=request.user,
                    **form.cleaned_data,
                )

            except UploadRejectedError as exc:
                form.upload_security_result = exc.result

                if exc.requires_incident:
                    handle_upload_rejection(
                        request=request,
                        source=UploadIncidentSource.WORKSPACE_RESOURCE,
                        result=exc.result,
                    )

                    error_message = (
                        "File blocked because potentially unsafe "
                        "content was detected. Please select "
                        "a different file."
                    )
                else:
                    error_message = (
                        "The file could not be safely verified. "
                        "Please try again later."
                    )

                form.add_error(
                    "uploaded_file",
                    error_message,
                )

            else:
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
    project = get_object_or_404(
        Project,
        slug=slug,
    )

    require_workspace_writable(
        project=project,
        user=request.user,
    )

    if request.method == "POST":
        form = WorkspaceLinkResourceForm(
            request.POST,
        )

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
def workspace_resource_delete(
    request,
    slug,
    resource_id,
):
    project = get_object_or_404(
        Project,
        slug=slug,
    )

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
