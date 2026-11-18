
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .github_validation import normalize_github_repository_url
from .models import Project


class GitHubRepositoryURLTests(SimpleTestCase):

    def test_valid_repository_url(self):
        result = normalize_github_repository_url(
            "https://github.com/example/my-project"
        )
        self.assertEqual(
            result,
            "https://github.com/example/my-project",
        )

    def test_git_suffix_is_removed(self):
        result = normalize_github_repository_url(
            "https://github.com/example/my-project.git"
        )
        self.assertEqual(
            result,
            "https://github.com/example/my-project",
        )

    def test_empty_url_is_allowed(self):
        self.assertEqual(
            normalize_github_repository_url(""),
            "",
        )

    def test_invalid_domain_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://example.com/owner/repository"
            )

    def test_http_url_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "http://github.com/owner/repository"
            )

    def test_missing_repository_name_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://github.com/owner"
            )

    def test_extra_path_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://github.com/owner/repository/issues"
            )

    def test_query_parameters_are_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://github.com/owner/repository?tab=readme"
            )

    def test_fragment_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://github.com/owner/repository#readme"
            )

    def test_fake_github_subdomain_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://github.com.evil.example/owner/repository"
            )

    def test_credentials_in_url_are_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_github_repository_url(
                "https://user:password@github.com/owner/repository"
            )

    def test_model_rejects_invalid_repository_url(self):
        project = Project(
            repository_url="https://example.com/owner/repository"
        )

        with self.assertRaises(ValidationError):
            project.clean()

    def test_model_normalizes_git_suffix(self):
        project = Project(
            repository_url="https://github.com/owner/repository.git"
        )

        project.clean()

        self.assertEqual(
            project.repository_url,
            "https://github.com/owner/repository",
        )
