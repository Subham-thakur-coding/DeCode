
from urllib.parse import urlsplit

from allauth.socialaccount.models import SocialAccount

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render

from .services import (
    GitHubAPIError,
    get_public_repositories,
    get_repository_branches,
    get_repository_commits,
    get_repository_details,
    get_repository_issues,
    get_repository_pull_requests,
    validate_github_username,
    validate_repository_name,
)


def get_linked_github_account(user):
    """
    Return the GitHub account linked to the current
    authenticated DeCode user.
    """
    return (
        SocialAccount.objects.filter(
            user=user,
            provider="github",
        )
        .order_by("pk")
        .first()
    )


def get_linked_github_username(account):
    """
    Resolve a valid GitHub username from Allauth data.

    The SocialAccount UID is normally a numeric GitHub
    account ID, so it must not be used as a username.
    """
    if account is None:
        return None

    extra_data = account.extra_data

    if not isinstance(extra_data, dict):
        return None

    username = extra_data.get("login")

    if not isinstance(username, str):
        return None

    try:
        return validate_github_username(username)
    except GitHubAPIError:
        return None


def get_safe_external_url(value):
    """
    Accept only absolute HTTP or HTTPS URLs with
    a valid hostname.

    Reject credentials, control characters, and
    potentially unsafe URL schemes.
    """
    if not isinstance(value, str):
        return ""

    if not value or value != value.strip():
        return ""

    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return ""

    try:
        parsed = urlsplit(value)

        if parsed.scheme.lower() not in {"http", "https"}:
            return ""

        if not parsed.hostname:
            return ""

        if parsed.username is not None:
            return ""

        if parsed.password is not None:
            return ""

        port = parsed.port

        if port is not None and not 1 <= port <= 65535:
            return ""

        if "\\" in parsed.netloc:
            return ""

        if any(char.isspace() for char in parsed.netloc):
            return ""

        if not parsed.netloc:
            return ""

    except (ValueError, AttributeError):
        return ""

    return value


@login_required
def github_dashboard(request):
    """
    Show public repositories owned by the logged-in
    developer's linked GitHub account.
    """
    github_account = get_linked_github_account(
        request.user
    )

    username = get_linked_github_username(
        github_account
    )

    context = {
        "github_account": github_account,
        "github_username": username,
        "repositories": [],
        "error": None,
    }

    if github_account is None:
        return render(
            request,
            "github_integration/dashboard.html",
            context,
        )

    if username is None:
        context["error"] = (
            "Your linked GitHub account has no valid username "
            "available. Please reconnect your GitHub account."
        )

        return render(
            request,
            "github_integration/dashboard.html",
            context,
        )

    try:
        context["repositories"] = get_public_repositories(
            username
        )

    except GitHubAPIError as exc:
        context["error"] = str(exc)

    return render(
        request,
        "github_integration/dashboard.html",
        context,
    )


@login_required
def repository_details(request, repository):
    """
    Display public repository information for the
    current developer's linked GitHub account.

    Each secondary API section loads independently.
    """
    github_account = get_linked_github_account(
        request.user
    )

    username = get_linked_github_username(
        github_account
    )

    if username is None:
        raise Http404(
            "No valid linked GitHub account was found."
        )

    try:
        repository = validate_repository_name(
            repository
        )

    except GitHubAPIError as exc:
        raise Http404(
            "Invalid repository."
        ) from exc

    context = {
        "github_username": username,
        "repository": None,
        "branches": [],
        "commits": [],
        "issues": [],
        "pull_requests": [],
        "error": None,
        "branches_error": None,
        "commits_error": None,
        "issues_error": None,
        "pull_requests_error": None,
    }

    try:
        repository_data = get_repository_details(
            username,
            repository,
        )

    except GitHubAPIError as exc:
        context["error"] = str(exc)

        return render(
            request,
            "github_integration/repository_details.html",
            context,
        )

    repository_data = repository_data.copy()

    repository_data["homepage"] = get_safe_external_url(
        repository_data.get("homepage")
    )

    context["repository"] = repository_data

    # Branches
    try:
        context["branches"] = get_repository_branches(
            username,
            repository,
        )

    except GitHubAPIError as exc:
        context["branches_error"] = str(exc)

    # Commits
    try:
        context["commits"] = get_repository_commits(
            username,
            repository,
        )

    except GitHubAPIError as exc:
        context["commits_error"] = str(exc)

    # Issues
    try:
        context["issues"] = get_repository_issues(
            username,
            repository,
        )

    except GitHubAPIError as exc:
        context["issues_error"] = str(exc)

    # Pull requests
    try:
        context["pull_requests"] = get_repository_pull_requests(
            username,
            repository,
        )

    except GitHubAPIError as exc:
        context["pull_requests_error"] = str(exc)

    return render(
        request,
        "github_integration/repository_details.html",
        context,
    )
