from urllib.parse import quote

import requests
from django.core.exceptions import ValidationError

from .github_validation import normalize_github_repository_url


GITHUB_API_BASE = "https://api.github.com"
REQUEST_TIMEOUT = (3, 8)
MAX_ITEMS = 10


class GitHubAPIError(Exception):
    """A GitHub API request could not be completed."""


class GitHubNotFoundError(GitHubAPIError):
    """The repository was not found or access was denied."""


class GitHubRateLimitError(GitHubAPIError):
    """GitHub's API rate limit has been reached."""


def get_repository_identity(repository_url):
    """
    Extract the GitHub owner and repository name
    from a validated repository URL.
    """
    normalized_url = normalize_github_repository_url(
        repository_url
    )

    if not normalized_url:
        raise ValidationError(
            "A GitHub repository URL is required."
        )

    owner, repository = normalized_url.removeprefix(
        "https://github.com/"
    ).split("/")

    return owner, repository


def _is_github_rate_limited(response):
    """Identify primary and secondary rate limits without retrying."""
    if response.status_code == 429:
        return True

    if response.status_code != 403:
        return False

    if response.headers.get("X-RateLimit-Remaining") == "0":
        return True

    # Retry-After is advisory. Never sleep inside a Django request.
    if response.headers.get("Retry-After") is not None:
        return True

    message = response.text.lower()
    return any(
        phrase in message
        for phrase in (
            "rate limit",
            "rate-limit",
            "secondary limit",
            "abuse detection",
            "abuse-detection",
        )
    )


def github_get(endpoint, params=None, token=None):
    """
    Perform a read-only request to the fixed GitHub API host.

    A token is used only when explicitly provided.
    """
    if not endpoint.startswith("/") or endpoint.startswith("//"):
        raise GitHubAPIError("Invalid GitHub API endpoint.")

    url = f"{GITHUB_API_BASE}{endpoint}"

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "DeCode-Developer-Community",
    }

    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise GitHubAPIError(
            "Unable to connect to GitHub right now."
        ) from exc

    if response.status_code == 404:
        raise GitHubNotFoundError(
            "Repository not found or not accessible."
        )

    if _is_github_rate_limited(response):
        raise GitHubRateLimitError(
            "GitHub API rate limit reached. "
            "Please try again later."
        )

    if response.status_code == 403:
        raise GitHubAPIError(
            "GitHub denied access to this resource."
        )

    if not response.ok:
        raise GitHubAPIError(
            f"GitHub API returned HTTP {response.status_code}."
        )

    try:
        return response.json()
    except ValueError as exc:
        raise GitHubAPIError(
            "GitHub returned an invalid response."
        ) from exc


def get_repository_details(
    repository_url,
    token=None,
    allow_private=False,
):
    owner, repository = get_repository_identity(repository_url)

    endpoint = (
        f"/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}"
    )

    data = github_get(endpoint, token=token)

    if not isinstance(data, dict):
        raise GitHubAPIError("Invalid repository information.")

    is_private = data.get("private")

    if not isinstance(is_private, bool):
        raise GitHubAPIError(
            "Repository visibility could not be verified."
        )

    if is_private and not (allow_private and token):
        raise GitHubNotFoundError(
            "This repository is not publicly accessible."
        )

    return {
        "name": data.get("name"),
        "full_name": data.get("full_name"),
        "description": data.get("description"),
        "html_url": data.get("html_url"),
        "language": data.get("language"),
        "stars": data.get("stargazers_count", 0),
        "forks": data.get("forks_count", 0),
        "open_issues": data.get("open_issues_count", 0),
        "default_branch": data.get("default_branch"),
        "updated_at": data.get("updated_at"),
        "visibility": "private" if is_private else "public",
    }


def get_repository_branches(repository_url, token=None):
    owner, repository = get_repository_identity(repository_url)

    endpoint = (
        f"/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}/branches"
    )

    if token is None:
        data = github_get(
            endpoint,
            params={"per_page": MAX_ITEMS},
        )
    else:
        data = github_get(
            endpoint,
            params={"per_page": MAX_ITEMS},
            token=token,
        )

    if not isinstance(data, list):
        raise GitHubAPIError("Invalid branches response.")

    return [
        {
            "name": branch.get("name"),
            "protected": branch.get("protected", False),
        }
        for branch in data
        if isinstance(branch, dict)
    ]


def get_repository_commits(repository_url, token=None):
    owner, repository = get_repository_identity(repository_url)

    endpoint = (
        f"/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}/commits"
    )

    kwargs = {
        "params": {"per_page": MAX_ITEMS},
    }

    if token is not None:
        kwargs["token"] = token

    data = github_get(endpoint, **kwargs)

    if not isinstance(data, list):
        raise GitHubAPIError("Invalid commits response.")

    commits = []

    for item in data:
        if not isinstance(item, dict):
            continue

        commit = item.get("commit")
        if not isinstance(commit, dict):
            # Ignore malformed entries instead of raising AttributeError.
            continue

        author = commit.get("author")
        if not isinstance(author, dict):
            author = {}

        message = commit.get("message", "")
        if not isinstance(message, str):
            message = ""

        commits.append({
            "sha": item.get("sha"),
            "message": message,
            "author": author.get("name"),
            "date": author.get("date"),
            "html_url": item.get("html_url"),
        })

    return commits


def get_repository_issues(repository_url, token=None):
    owner, repository = get_repository_identity(repository_url)

    endpoint = (
        f"/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}/issues"
    )

    kwargs = {
        "params": {
            "state": "open",
            "per_page": MAX_ITEMS,
        },
    }

    if token is not None:
        kwargs["token"] = token

    data = github_get(endpoint, **kwargs)

    if not isinstance(data, list):
        raise GitHubAPIError("Invalid issues response.")

    return [
        {
            "number": item.get("number"),
            "title": item.get("title"),
            "html_url": item.get("html_url"),
            "created_at": item.get("created_at"),
        }
        for item in data
        if isinstance(item, dict)
        and "pull_request" not in item
    ]


def get_repository_pull_requests(
    repository_url,
    token=None,
):
    owner, repository = get_repository_identity(repository_url)

    endpoint = (
        f"/repos/{quote(owner, safe='')}/"
        f"{quote(repository, safe='')}/pulls"
    )

    kwargs = {
        "params": {
            "state": "open",
            "per_page": MAX_ITEMS,
        },
    }

    if token is not None:
        kwargs["token"] = token

    data = github_get(endpoint, **kwargs)

    if not isinstance(data, list):
        raise GitHubAPIError(
            "Invalid pull requests response."
        )

    return [
        {
            "number": item.get("number"),
            "title": item.get("title"),
            "html_url": item.get("html_url"),
            "created_at": item.get("created_at"),
        }
        for item in data
        if isinstance(item, dict)
    ]


def get_repository_overview(
    repository_url,
    token=None,
    allow_private=False,
):
    """
    Retrieve a GitHub repository overview.

    Public requests use no token. Private access requires
    an explicitly provided installation token.
    """
    if token is None:
        details = get_repository_details(repository_url)
    else:
        details = get_repository_details(
            repository_url,
            token=token,
            allow_private=allow_private,
        )

    results = {
        "details": details,
        "branches": [],
        "commits": [],
        "issues": [],
        "pull_requests": [],
        "warnings": [],
    }

    sections = (
        ("branches", get_repository_branches),
        ("commits", get_repository_commits),
        ("issues", get_repository_issues),
        ("pull_requests", get_repository_pull_requests),
    )

    for name, fetcher in sections:
        try:
            if token is None:
                results[name] = fetcher(repository_url)
            else:
                results[name] = fetcher(
                    repository_url,
                    token=token,
                )
        except GitHubAPIError as exc:
            results["warnings"].append(
                f"Could not load "
                f"{name.replace('_', ' ')}: {exc}"
            )

    return results
