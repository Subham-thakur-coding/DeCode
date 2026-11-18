
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from profiles.models import DeveloperProfile
from projects.models import Project, ProjectMembership
from projects.services import (
    accept_application,
    apply_to_project,
    complete_project,
    create_project,
    create_project_role,
    publish_project,
    start_project,
)


User = get_user_model()


class DeveloperProjectPortfolioTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="portfolio-profile-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="portfolio-profile-member@example.com",
            password="TestPassword123!",
        )

        cls.visitor = User.objects.create_user(
            email="portfolio-profile-visitor@example.com",
            password="TestPassword123!",
        )

        cls.owner_profile, _ = DeveloperProfile.objects.get_or_create(
            user=cls.owner,
        )

        cls.member_profile, _ = DeveloperProfile.objects.get_or_create(
            user=cls.member,
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="Portfolio Synchronization Project",
            summary="Testing automatic project portfolio updates.",
            description="A collaborative Django project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Backend Developer",
            positions=1,
        )

        publish_project(
            project=self.project,
            user=self.owner,
        )

        application = apply_to_project(
            project=self.project,
            applicant=self.member,
            role=self.role,
            message="I would like to contribute.",
        )

        accept_application(
            application=application,
            reviewer=self.owner,
        )

        self.owner_url = reverse(
            "profiles:detail",
            kwargs={"username": self.owner_profile.username},
        )

        self.member_url = reverse(
            "profiles:detail",
            kwargs={"username": self.member_profile.username},
        )

    def test_accepted_project_appears_on_member_profile(self):
        self.client.force_login(self.member)

        response = self.client.get(self.member_url)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            self.project,
            response.context["ongoing_projects"],
        )
        self.assertEqual(
            response.context["ongoing_projects_count"],
            1,
        )

    def test_project_appears_on_owner_profile(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.owner_url)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            self.project,
            response.context["ongoing_projects"],
        )

    def test_project_completion_updates_member_portfolio(self):
        start_project(
            project=self.project,
            user=self.owner,
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        self.client.force_login(self.member)

        response = self.client.get(self.member_url)

        self.assertNotIn(
            self.project,
            response.context["ongoing_projects"],
        )
        self.assertIn(
            self.project,
            response.context["completed_projects"],
        )
        self.assertEqual(
            response.context["completed_projects_count"],
            1,
        )

    def test_project_completion_updates_owner_portfolio(self):
        start_project(
            project=self.project,
            user=self.owner,
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        self.client.force_login(self.owner)

        response = self.client.get(self.owner_url)

        self.assertNotIn(
            self.project,
            response.context["ongoing_projects"],
        )
        self.assertIn(
            self.project,
            response.context["completed_projects"],
        )

    def test_private_project_visible_to_profile_owner(self):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.client.force_login(self.member)

        response = self.client.get(self.member_url)

        self.assertIn(
            self.project,
            response.context["ongoing_projects"],
        )

    def test_private_project_hidden_from_other_profile_visitors(self):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.client.force_login(self.visitor)

        response = self.client.get(self.member_url)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            self.project,
            response.context["ongoing_projects"],
        )
        self.assertNotContains(
            response,
            "Portfolio Synchronization Project",
        )

    def test_private_project_hidden_from_guest(self):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        response = self.client.get(self.member_url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Portfolio Synchronization Project",
        )

    def test_draft_project_visible_only_to_owner(self):
        draft = create_project(
            owner=self.owner,
            title="Private Draft Portfolio Project",
            summary="An unpublished project.",
            description="Draft project description.",
        )

        draft.is_public = False
        draft.save(update_fields=["is_public"])

        self.client.force_login(self.owner)

        response = self.client.get(self.owner_url)

        self.assertIn(
            draft,
            response.context["draft_projects"],
        )

        self.client.force_login(self.visitor)

        response = self.client.get(self.owner_url)

        self.assertNotIn(
            draft,
            response.context["draft_projects"],
        )
        self.assertNotContains(
            response,
            "Private Draft Portfolio Project",
        )

    def test_owner_and_member_labels_render(self):
        self.client.force_login(self.owner)

        owner_response = self.client.get(self.owner_url)

        self.assertContains(
            owner_response,
            "Project owner",
        )

        self.client.force_login(self.member)

        member_response = self.client.get(self.member_url)

        self.assertContains(
            member_response,
            "Contributor",
        )

    def test_accepted_member_has_membership_record(self):
        self.assertTrue(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.member,
                membership_role=ProjectMembership.MembershipRole.MEMBER,
            ).exists()
        )
