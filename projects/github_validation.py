
import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError


GITHUB_COMPONENT = re.compile(r"^[A-Za-z0-9_.-]+$")
GITHUB_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def normalize_github_repository_url(value):
    """
    Validate a GitHub repository URL and return its canonical URL.

    This checks URL structure only. It does not verify that the
    repository exists or that the user owns it.
    """
    value = (value or "").strip()

    if not value:
        return ""

    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ValidationError(
            "Enter a valid GitHub repository URL."
        )

    if (
        parsed.scheme != "https"
        or parsed.netloc != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValidationError(
            "Use an HTTPS GitHub repository URL, such as "
            "https://github.com/owner/repository."
        )

    parts = parsed.path.strip("/").split("/")

    if len(parts) != 2:
        raise ValidationError(
            "Enter a repository URL containing a GitHub owner "
            "and repository name."
        )

    owner, repository = parts

    if repository.endswith(".git"):
        repository = repository[:-4]

    if (
        not GITHUB_OWNER.fullmatch(owner)
        or not GITHUB_COMPONENT.fullmatch(repository)
        or repository in {".", ".."}
        or repository.startswith(".")
    ):
        raise ValidationError(
            "The GitHub owner or repository name is invalid."
        )

    return f"https://github.com/{owner}/{repository}"


def validate_github_repository_url(value):
    normalize_github_repository_url(value)
