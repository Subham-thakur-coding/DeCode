
import os

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)

import django

django.setup()

from projects.github_api import (
    GitHubAPIError,
    get_repository_details,
)


def main():
    print("Testing GitHub API connection...")

    try:
        repository = get_repository_details(
            "https://github.com/django/django"
        )

        print("Repository:", repository["full_name"])
        print("Description:", repository["description"])
        print("Language:", repository["language"])
        print("Stars:", repository["stars"])
        print("Default branch:", repository["default_branch"])
        print("Visibility:", repository["visibility"])
        print("GitHub API connection successful!")

    except GitHubAPIError as exc:
        print("GitHub API error:", exc)

    except Exception as exc:
        print("Unexpected error:", type(exc).__name__, str(exc))


if __name__ == "__main__":
    main()
