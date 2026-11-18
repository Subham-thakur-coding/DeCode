import hashlib

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, render

from .github_api import (
    GitHubAPIError,
    GitHubNotFoundError,
    get_repository_identity,
    get_repository_overview,
)
from .github_app import get_private_repository_token
from .models import Project


CACHE_TIMEOUT = 60
OVERVIEW_SECTIONS = (
    "branches",
    "commits",
    "issues",
    "pull_requests",
    "warnings",
)


def _cache_key(project, scope, user_id=None):
    """Separate public data from user-scoped private data."""
    repository_hash = hashlib.sha256(
        project.repository_url.encode("utf-8")
    ).hexdigest()

    if scope == "private":
        return (
            f"decode:github:private:"
            f"{project.pk}:{user_id}:{repository_hash}"
        )

    return f"decode:github:public:{project.pk}:{repository_hash}"


def _validate_overview(project, overview, *, private):
    """Reject unverified or mismatched private repository data."""
    if not isinstance(overview, dict):
        raise GitHubAPIError("Invalid repository overview.")

    details = overview.get("details")
    if not isinstance(details, dict):
        raise GitHubAPIError("Invalid repository details.")

    visibility = details.get("visibility")
    if private:
        if visibility != "private":
            raise GitHubAPIError("Private repository visibility is unverified.")

        owner, repository = get_repository_identity(project.repository_url)
        expected = f"{owner}/{repository}"
        full_name = details.get("full_name")
        if not isinstance(full_name, str) or full_name.casefold() != expected.casefold():
            raise GitHubAPIError("Repository identity does not match.")

        for section in OVERVIEW_SECTIONS:
            values = overview.get(section)
            if not isinstance(values, list):
                raise GitHubAPIError("Invalid repository overview section.")
            if section == "warnings":
                if not all(isinstance(item, str) for item in values):
                    raise GitHubAPIError("Invalid repository warnings.")
            elif not all(isinstance(item, dict) for item in values):
                raise GitHubAPIError("Invalid repository entries.")
    elif visibility is not None and visibility != "public":
        raise GitHubNotFoundError("Repository is not public.")

    return overview


def _get_public_overview(project):
    """Only explicitly public data is stored in the shared cache."""
    key = _cache_key(project, "public")
    overview = cache.get(key)

    if overview is not None:
        try:
            _validate_overview(project, overview, private=False)
            # A shared cache must never serve data with unknown visibility.
            if overview["details"].get("visibility") == "public":
                return overview
        except GitHubAPIError:
            pass
        cache.delete(key)

    overview = get_repository_overview(project.repository_url)
    _validate_overview(project, overview, private=False)

    # Legacy mocked results with missing visibility may be displayed,
    # but are never placed in the public cache.
    if overview["details"].get("visibility") == "public":
        cache.set(key, overview, timeout=CACHE_TIMEOUT)

    return overview


def _get_private_overview(project, user):
    """Reauthorize on every request, including private cache hits."""
    token = get_private_repository_token(user, project.repository_url)
    key = _cache_key(project, "private", user_id=user.pk)
    overview = cache.get(key)

    if overview is not None:
        try:
            return _validate_overview(project, overview, private=True)
        except (GitHubAPIError, ValidationError):
            cache.delete(key)

    overview = get_repository_overview(
        project.repository_url,
        token=token,
        allow_private=True,
    )
    _validate_overview(project, overview, private=True)
    cache.set(key, overview, timeout=CACHE_TIMEOUT)
    return overview


def project_github_dashboard(request, slug):
    project = get_object_or_404(
        Project.objects.select_related("owner"),
        slug=slug,
    )

    is_owner = (
        request.user.is_authenticated
        and request.user.is_active
        and project.owner_id == request.user.pk
    )

    if not is_owner and (
        not project.is_public
        or project.status in (
            Project.Status.DRAFT,
            Project.Status.CANCELLED,
        )
    ):
        raise Http404("Project not found.")

    if not project.repository_url:
        raise Http404("No GitHub repository is linked.")

    overview = None
    github_error = None

    try:
        try:
            overview = _get_public_overview(project)
        except GitHubNotFoundError:
            if not is_owner:
                raise
            overview = _get_private_overview(project, request.user)
    except (GitHubAPIError, ValidationError):
        github_error = (
            "GitHub repository information is currently "
            "unavailable. Please try again later."
        )

    return render(
        request,
        "projects/github_dashboard.html",
        {
            "project": project,
            "overview": overview,
            "github_error": github_error,
        },
    )
