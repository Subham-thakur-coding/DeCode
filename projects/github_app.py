"""GitHub App installation authorization for DeCode project owners.

Only installation access tokens are returned to server-side callers.
"""

import os
import time
from pathlib import Path
from urllib.parse import quote

import jwt
import requests
from allauth.socialaccount.models import SocialAccount

from .github_api import (
    GITHUB_API_BASE,
    GitHubAPIError,
    GitHubNotFoundError,
    REQUEST_TIMEOUT,
    get_repository_identity,
)


def _get_configuration():
    """Load App credentials; legacy installation ID is no longer required."""
    app_id = os.environ.get("GITHUB_APP_ID", "").strip()
    installation_id = os.environ.get("GITHUB_INSTALLATION_ID", "").strip()
    key_path = os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", "").strip()

    if not (app_id.isdecimal() and key_path):
        raise GitHubAPIError("GitHub App configuration is incomplete.")

    # Preserve the three-value contract for existing integrations/tests.
    return app_id, installation_id, key_path


def _create_app_jwt(app_id, key_path):
    try:
        private_key = Path(key_path).read_bytes()
        now = int(time.time())
        return jwt.encode(
            {"iat": now - 60, "exp": now + 540, "iss": app_id},
            private_key,
            algorithm="RS256",
        )
    except (OSError, ValueError, jwt.PyJWTError) as exc:
        raise GitHubAPIError("GitHub App authentication failed.") from exc


def _app_request(method, endpoint, app_jwt, json=None):
    if not endpoint.startswith("/") or endpoint.startswith("//"):
        raise GitHubAPIError("Invalid GitHub App endpoint.")

    headers = {
        "Authorization": f"Bearer {app_jwt}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "DeCode-Developer-Community",
    }

    try:
        response = requests.request(
            method,
            f"{GITHUB_API_BASE}{endpoint}",
            headers=headers,
            json=json,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise GitHubAPIError("Unable to contact GitHub.") from exc

    if response.status_code == 404:
        raise GitHubNotFoundError("Repository unavailable.")
    if not response.ok:
        raise GitHubAPIError("GitHub App request was rejected.")

    try:
        data = response.json()
    except ValueError as exc:
        raise GitHubAPIError("GitHub returned an invalid response.") from exc

    if not isinstance(data, dict):
        raise GitHubAPIError("GitHub returned unexpected information.")
    return data


def get_private_repository_token(user, repository_url):
    """Get a repository-scoped installation token for the linked owner.

    The repository's own GitHub App installation is discovered dynamically,
    allowing separate DeCode developers to install the same App. Organization
    installations are deliberately not supported by this initial policy.
    """
    if not (user.is_authenticated and user.is_active):
        raise GitHubNotFoundError("Repository unavailable.")

    owner, repository = get_repository_identity(repository_url)
    app_id, _legacy_installation_id, key_path = _get_configuration()
    app_jwt = _create_app_jwt(app_id, key_path)

    # GitHub returns the installation associated with this specific repo.
    # This avoids a globally configured installation ID for all developers.
    installation = _app_request(
        "GET",
        f"/repos/{quote(owner, safe='')}/{quote(repository, safe='')}/installation",
        app_jwt,
    )

    installation_id = installation.get("id")
    account = installation.get("account")
    if not isinstance(account, dict):
        raise GitHubNotFoundError("Repository unavailable.")

    account_id = account.get("id")
    account_login = account.get("login")
    if not (
        type(installation_id) is int
        and installation_id > 0
        and account.get("type") == "User"
        and type(account_id) is int
        and account_id > 0
        and isinstance(account_login, str)
        and owner.casefold() == account_login.casefold()
    ):
        raise GitHubNotFoundError("Repository unavailable.")

    if not SocialAccount.objects.filter(
        user=user,
        provider="github",
        uid=str(account_id),
    ).exists():
        raise GitHubNotFoundError("Repository unavailable.")

    token_data = _app_request(
        "POST",
        f"/app/installations/{installation_id}/access_tokens",
        app_jwt,
        json={"repositories": [repository]},
    )
    token = token_data.get("token")
    if not isinstance(token, str) or not token:
        raise GitHubAPIError("GitHub did not issue an installation token.")
    return token
