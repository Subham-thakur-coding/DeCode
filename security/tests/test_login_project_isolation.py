"""HTTP login and project creation during scanner outage."""

from django.contrib.auth import (
    SESSION_KEY,
    get_user_model,
)

from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership

from security.tests.test_positive_path_isolation import (
    scanner_outage,
)


User = get_user_model()


class LoginAndProjectIsolationTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.password = "SyntheticTestPassword123!"

        cls.developer = User.objects.create_user(
            email="outage-developer@example.com",
            password=cls.password,
            first_name="Outage",
            last_name="Developer",
            is_active=True,
            is_email_verified=True,
        )

    def test_login_succeeds_during_scanner_outage(self):

        self.assertNotIn(
            SESSION_KEY,
            self.client.session,
        )

        with scanner_outage():

            response = self.client.post(
                reverse("accounts:login"),
                {
                    "email": self.developer.email,
                    "password": self.password,
                },
            )

            self.assertRedirects(
                response,
                reverse("core:home"),
                fetch_redirect_response=False,
            )

            self.assertEqual(
                self.client.session.get(SESSION_KEY),
                str(self.developer.pk),
            )

            self.assertTrue(
                response.wsgi_request.user.is_authenticated
            )

            self.assertEqual(
                response.wsgi_request.user.pk,
                self.developer.pk,
            )

            self.developer.refresh_from_db()

            self.assertIsNotNone(
                self.developer.last_login
            )

    def test_project_creation_succeeds_during_scanner_outage(self):

        self.client.force_login(self.developer)

        title = "Scanner Outage Project"

        self.assertFalse(
            Project.objects.filter(
                owner=self.developer,
                title=title,
            ).exists()
        )

        with scanner_outage():

            response = self.client.post(
                reverse("projects:create"),
                {
                    "title": title,
                    "summary": "Project creation isolation test.",
                    "description": (
                        "A harmless text-only development project."
                    ),
                    "goals": "Verify scanner failure isolation.",
                    "repository_url": "",
                    "demo_url": "",
                    "is_public": "on",
                },
            )

            self.assertEqual(
                response.status_code,
                302,
            )

            project = Project.objects.get(
                owner=self.developer,
                title=title,
            )

            self.assertEqual(
                project.status,
                Project.Status.DRAFT,
            )

            self.assertEqual(
                project.summary,
                "Project creation isolation test.",
            )

            self.assertEqual(
                project.description,
                "A harmless text-only development project.",
            )

            self.assertEqual(
                project.goals,
                "Verify scanner failure isolation.",
            )

            self.assertTrue(project.is_public)
            self.assertTrue(project.slug)

            self.assertRedirects(
                response,
                reverse(
                    "projects:detail",
                    kwargs={"slug": project.slug},
                ),
                fetch_redirect_response=False,
            )

            membership = ProjectMembership.objects.get(
                project=project,
                user=self.developer,
            )

            self.assertEqual(
                membership.membership_role,
                ProjectMembership.MembershipRole.OWNER,
            )

            self.assertEqual(
                ProjectMembership.objects.filter(
                    project=project,
                    membership_role=(
                        ProjectMembership.MembershipRole.OWNER
                    ),
                ).count(),
                1,
            )
