
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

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
