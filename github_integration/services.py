
import json
import re
import hashlib

from django.core.cache import cache
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener

from django.conf import settings


GITHUB_USERNAME_PATTERN = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$"
)

GITHUB_REPOSITORY_PATTERN = re.compile(
    r"^[A-Za-z0-9_.-]{1,100}$"
)

GITHUB_API_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class _NoGitHubRedirects(HTTPRedirectHandler):
    """Prevent automatic redirects away from the requested API URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urlopen(request, timeout):
    """Make a GitHub API request without following HTTP redirects."""
    opener = build_opener(_NoGitHubRedirects())
    return opener.open(request, timeout=timeout)



class GitHubAPIError(Exception):
    """A safe error that can be displayed to a developer."""


def validate_github_username(username):
    if not isinstance(username, str):
        raise GitHubAPIError("Invalid GitHub username.")

    username = username.strip()

    if not GITHUB_USERNAME_PATTERN.fullmatch(username):
        raise GitHubAPIError("Invalid GitHub username.")

    return username


def validate_repository_name(repository):
    if not isinstance(repository, str):
        raise GitHubAPIError("Invalid repository name.")

    if (
        not GITHUB_REPOSITORY_PATTERN.fullmatch(repository)
        or repository in {".", ".."}
    ):
        raise GitHubAPIError("Invalid repository name.")

    return repository

def github_api_get(endpoint, params=None):
    """
    Perform a read-only request to GitHub's public REST API.

    Successful responses are cached using Django's cache framework.

    API errors are never cached.
    """
    base_url = settings.GITHUB_API_BASE_URL.rstrip("/")

    url = f"{base_url}/{endpoint.lstrip('/')}"

    if params:
        url = f"{url}?{urlencode(params)}"

    # Determine cache duration from the requested endpoint.
    path = endpoint.strip("/")

    if path.startswith("users/") and path.endswith("/repos"):
        cache_type = "repositories"
    elif path.endswith("/branches"):
        cache_type = "branches"
    elif path.endswith("/commits"):
        cache_type = "commits"
    elif path.endswith("/issues"):
        cache_type = "issues"
    elif path.endswith("/pulls"):
        cache_type = "pull_requests"
    else:
        cache_type = "details"

    cache_ttl = settings.GITHUB_API_CACHE_TTL.get(
        cache_type,
        60,
    )

    # Hash the complete URL to avoid unsafe or excessively
    # long cache keys.
    url_hash = hashlib.sha256(
        url.encode("utf-8")
    ).hexdigest()

    cache_key = f"decode:github:public:v1:{url_hash}"

    # A cached empty list or dictionary is still a valid hit.
    cached_response = cache.get(cache_key)

    if cached_response is not None:
        return cached_response

    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "DeCode-GitHub-Integration",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )

    try:
        with urlopen(
            request,
            timeout=settings.GITHUB_API_TIMEOUT,
        ) as response:
            payload = response.read(
                GITHUB_API_MAX_RESPONSE_BYTES + 1
            )

        if len(payload) > GITHUB_API_MAX_RESPONSE_BYTES:
            raise GitHubAPIError(
                "GitHub returned more data than expected."
            )

        data = json.loads(payload.decode("utf-8"))

        # Cache only after the request and JSON parsing succeed.
        if cache_ttl > 0:
            cache.set(
                cache_key,
                data,
                timeout=cache_ttl,
            )

        return data

    except HTTPError as exc:
        if exc.code == 404:
            raise GitHubAPIError(
                "The requested GitHub resource was not found."
            ) from exc

        if exc.code in {403, 429}:
            raise GitHubAPIError(
                "GitHub's API rate limit may have been reached "
                "or access may be restricted. Try again later."
            ) from exc

        if exc.code == 401:
            raise GitHubAPIError(
                "GitHub rejected the API request."
            ) from exc

        raise GitHubAPIError(
            "GitHub could not complete this request."
        ) from exc

    except (URLError, TimeoutError, OSError) as exc:
        raise GitHubAPIError(
            "GitHub is temporarily unavailable. "
            "Please try again later."
        ) from exc

    except (ValueError, UnicodeError) as exc:
        raise GitHubAPIError(
            "GitHub returned an invalid response."
        ) from exc

def build_repository_url(username, repository):
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    return (
        "https://github.com/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}"
    )


def get_public_repositories(username):
    """
    Return up to 100 recently updated public repositories
    owned by the supplied GitHub username.
    """
    username = validate_github_username(username)

    data = github_api_get(
        f"users/{quote(username, safe='')}/repos",
        {
            "type": "owner",
            "sort": "updated",
            "direction": "desc",
            "per_page": 100,
        },
    )

    if not isinstance(data, list):
        raise GitHubAPIError(
            "GitHub returned an unexpected response."
        )

    repositories = []

    for item in data:
        if not isinstance(item, dict):
            continue

        owner = item.get("owner")

        if not isinstance(owner, dict):
            continue

        if str(owner.get("login", "")).lower() != username.lower():
            continue

        name = item.get("name")
        full_name = item.get("full_name")

        if not isinstance(name, str):
            continue

        if not isinstance(full_name, str):
            continue

        if not GITHUB_REPOSITORY_PATTERN.fullmatch(name):
            continue

        if name in {".", ".."}:
            continue

        if item.get("private"):
            continue

        repositories.append(
            {
                "name": name,
                "full_name": full_name,
                "description": item.get("description") or "",
                "url": build_repository_url(username, name),
                "language": item.get("language") or "Not specified",
                "stars": item.get("stargazers_count") or 0,
                "forks": item.get("forks_count") or 0,
                "updated_at": item.get("updated_at"),
                "private": False,
            }
        )

    return repositories


def get_repository_details(username, repository):
    """
    Retrieve the overview of one public repository.

    Private repositories are not supported in this phase.
    """
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    data = github_api_get(
        "repos/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}"
    )

    if not isinstance(data, dict):
        raise GitHubAPIError(
            "GitHub returned an unexpected repository response."
        )

    owner = data.get("owner")

    if not isinstance(owner, dict):
        raise GitHubAPIError(
            "GitHub returned invalid repository ownership data."
        )

    if str(owner.get("login", "")).lower() != username.lower():
        raise GitHubAPIError(
            "This repository does not belong to the linked "
            "GitHub account."
        )

    if data.get("private"):
        raise GitHubAPIError(
            "Private repositories are not supported yet."
        )

    actual_name = data.get("name")

    if not isinstance(actual_name, str):
        raise GitHubAPIError(
            "GitHub returned an invalid repository name."
        )

    actual_name = validate_repository_name(actual_name)

    if actual_name.lower() != repository.lower():
        raise GitHubAPIError(
            "The repository name does not match the request."
        )

    return {
        "name": actual_name,
        "full_name": data.get("full_name") or (
            f"{username}/{actual_name}"
        ),
        "description": data.get("description") or "",
        "url": build_repository_url(username, actual_name),
        "language": data.get("language") or "Not specified",
        "stars": data.get("stargazers_count") or 0,
        "forks": data.get("forks_count") or 0,
        "watchers": data.get("subscribers_count") or 0,
        "open_issues": data.get("open_issues_count") or 0,
        "default_branch": data.get("default_branch") or "",
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
        "pushed_at": data.get("pushed_at"),
        "homepage": data.get("homepage") or "",
        "size": data.get("size") or 0,
        "archived": bool(data.get("archived", False)),
        "fork": bool(data.get("fork", False)),
        "private": False,
    }


def get_repository_branches(username, repository):
    """
    Retrieve up to 100 branches of a public repository.
    """
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    data = github_api_get(
        "repos/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}/branches",
        {
            "per_page": 100,
        },
    )

    if not isinstance(data, list):
        raise GitHubAPIError(
            "GitHub returned an unexpected branches response."
        )

    branches = []

    for item in data:
        if not isinstance(item, dict):
            continue

        name = item.get("name")

        if not isinstance(name, str) or not name:
            continue

        commit = item.get("commit") or {}

        if not isinstance(commit, dict):
            commit = {}

        branches.append(
            {
                "name": name,
                "protected": bool(item.get("protected", False)),
                "commit_sha": commit.get("sha") or "",
            }
        )

    return branches


def get_repository_commits(username, repository):
    """
    Retrieve up to 20 recent commits of a public repository.
    """
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    data = github_api_get(
        "repos/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}/commits",
        {
            "per_page": 20,
        },
    )

    if not isinstance(data, list):
        raise GitHubAPIError(
            "GitHub returned an unexpected commits response."
        )

    commits = []

    for item in data:
        if not isinstance(item, dict):
            continue

        sha = item.get("sha")

        if not isinstance(sha, str):
            continue

        if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            continue

        commit = item.get("commit") or {}

        if not isinstance(commit, dict):
            continue

        author = commit.get("author") or {}

        if not isinstance(author, dict):
            author = {}

        message = commit.get("message") or ""

        if not isinstance(message, str):
            message = ""

        commits.append(
            {
                "sha": sha,
                "short_sha": sha[:7],
                "message": message.splitlines()[0] if message else "",
                "author": author.get("name") or "Unknown",
                "date": author.get("date"),
                "url": (
                    build_repository_url(username, repository)
                    + "/commit/"
                    + sha
                ),
            }
        )

    return commits


def get_repository_issues(username, repository):
    """
    Retrieve up to 30 recently updated issues.

    The GitHub Issues API also returns pull requests.
    Those entries are explicitly excluded here.

    This is a single-page preview, not a complete
    historical issue listing.
    """
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    data = github_api_get(
        "repos/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}/issues",
        {
            "state": "all",
            "sort": "updated",
            "direction": "desc",
            "per_page": 30,
        },
    )

    if not isinstance(data, list):
        raise GitHubAPIError(
            "GitHub returned an unexpected issues response."
        )

    issues = []
    repository_url = build_repository_url(username, repository)

    for item in data:
        if not isinstance(item, dict):
            continue

        if "pull_request" in item:
            continue

        number = item.get("number")

        if type(number) is not int or number <= 0:
            continue

        title = item.get("title")

        if not isinstance(title, str):
            continue

        state = item.get("state")

        if state not in {"open", "closed"}:
            continue

        user = item.get("user")
        author = (
            user.get("login")
            if isinstance(user, dict)
            else None
        )

        if not isinstance(author, str) or not author:
            author = "Unknown"

        raw_labels = item.get("labels")
        labels = []

        if isinstance(raw_labels, list):
            for label in raw_labels[:10]:
                if not isinstance(label, dict):
                    continue

                label_name = label.get("name")

                if isinstance(label_name, str) and label_name:
                    labels.append(label_name)

        issues.append(
            {
                "number": number,
                "title": title,
                "state": state,
                "author": author,
                "labels": labels,
                "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"),
                "closed_at": item.get("closed_at"),
                "comments": item.get("comments") or 0,
                "url": f"{repository_url}/issues/{number}",
            }
        )

    return issues


def get_repository_pull_requests(username, repository):
    """
    Retrieve up to 30 recently updated pull requests.

    Distinguish open, closed, and merged pull requests
    using the merged_at field.

    This is a single-page preview, not a complete
    historical pull-request listing.
    """
    username = validate_github_username(username)
    repository = validate_repository_name(repository)

    data = github_api_get(
        "repos/"
        f"{quote(username, safe='')}/"
        f"{quote(repository, safe='')}/pulls",
        {
            "state": "all",
            "sort": "updated",
            "direction": "desc",
            "per_page": 30,
        },
    )

    if not isinstance(data, list):
        raise GitHubAPIError(
            "GitHub returned an unexpected pull requests response."
        )

    pull_requests = []
    repository_url = build_repository_url(username, repository)

    for item in data:
        if not isinstance(item, dict):
            continue

        number = item.get("number")

        if type(number) is not int or number <= 0:
            continue

        title = item.get("title")

        if not isinstance(title, str):
            continue

        raw_state = item.get("state")

        if raw_state not in {"open", "closed"}:
            continue

        merged_at = item.get("merged_at")

        if raw_state == "closed" and merged_at:
            state = "merged"
        else:
            state = raw_state

        user = item.get("user")
        author = (
            user.get("login")
            if isinstance(user, dict)
            else None
        )

        if not isinstance(author, str) or not author:
            author = "Unknown"

        head = item.get("head")
        base = item.get("base")

        head_branch = (
            head.get("ref")
            if isinstance(head, dict)
            else None
        )

        base_branch = (
            base.get("ref")
            if isinstance(base, dict)
            else None
        )

        if not isinstance(head_branch, str):
            head_branch = ""

        if not isinstance(base_branch, str):
            base_branch = ""

        pull_requests.append(
            {
                "number": number,
                "title": title,
                "state": state,
                "draft": bool(item.get("draft", False)),
                "author": author,
                "head_branch": head_branch,
                "base_branch": base_branch,
                "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"),
                "closed_at": item.get("closed_at"),
                "merged_at": merged_at,
                "url": f"{repository_url}/pull/{number}",
            }
        )

    return pull_requests
