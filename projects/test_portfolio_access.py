
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Project, ProjectMembership
from .services import (
    accept_application,
    apply_to_project,
    create_project,
    create_project_role,
    publish_project,
)


User = get_user_model()


class ProjectPortfolioAccessTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="portfolio-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="portfolio-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="portfolio-outsider@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="Private Portfolio Test Project",
            summary="Testing private project access.",
            description="A collaborative development project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Django Developer",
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
            message="I want to join this project.",
        )

        accept_application(
            application=application,
            reviewer=self.owner,
        )

        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.detail_url = reverse(
            "projects:detail",
            kwargs={"slug": self.project.slug},
        )

    def test_owner_can_view_private_project(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

    def test_accepted_member_can_view_private_project(self):
        self.client.force_login(self.member)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Private Portfolio Test Project",
        )

    def test_outsider_cannot_view_private_project(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_guest_cannot_view_private_project(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_member_can_find_private_project_in_workspace(self):
        self.client.force_login(self.member)

        response = self.client.get(
            reverse("projects:mine")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Private Portfolio Test Project",
        )

    def test_draft_project_remains_owner_only(self):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])

        self.client.force_login(self.member)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_cancelled_project_remains_owner_only(self):
        self.project.status = Project.Status.CANCELLED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.member)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_accepted_membership_exists(self):
        self.assertTrue(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.member,
                membership_role=ProjectMembership.MembershipRole.MEMBER,
            ).exists()
        )
