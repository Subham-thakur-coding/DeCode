
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership
from projects.services import (
    accept_application,
    apply_to_project,
    complete_project,
    create_project,
    create_project_role,
    publish_project,
    reject_application,
    start_project,
)

from workspace.permissions import (
    get_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)


User = get_user_model()


class WorkspacePermissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="workspace-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="workspace-outsider@example.com",
            password="TestPassword123!",
        )

        cls.pending_user = User.objects.create_user(
            email="workspace-pending@example.com",
            password="TestPassword123!",
        )

        cls.rejected_user = User.objects.create_user(
            email="workspace-rejected@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="Workspace Permission Test Project",
            summary="Testing private workspace access.",
            description="A collaborative development project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Backend Developer",
            positions=3,
        )

        publish_project(
            project=self.project,
            user=self.owner,
        )

        # The service updates a separate locked Project instance.
        # Refresh our test instance to reflect the published status.
        self.project.refresh_from_db()

        member_application = apply_to_project(
            project=self.project,
            applicant=self.member,
            role=self.role,
        )

        accept_application(
            application=member_application,
            reviewer=self.owner,
        )

        apply_to_project(
            project=self.project,
            applicant=self.pending_user,
            role=self.role,
        )

        rejected_application = apply_to_project(
            project=self.project,
            applicant=self.rejected_user,
            role=self.role,
        )

        reject_application(
            application=rejected_application,
            reviewer=self.owner,
        )

        self.url = reverse(
            "workspace:dashboard",
            kwargs={"slug": self.project.slug},
        )

    def test_owner_can_access_workspace(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_owner"])
        self.assertTrue(response.context["can_manage_tasks"])

    def test_accepted_member_can_access_workspace(self):
        self.client.force_login(self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_member"])
        self.assertFalse(response.context["can_manage_tasks"])

    def test_outsider_cannot_access_workspace(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_pending_applicant_cannot_access_workspace(self):
        self.client.force_login(self.pending_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_rejected_applicant_cannot_access_workspace(self):
        self.client.force_login(self.rejected_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_guest_must_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response.url)

    def test_draft_project_workspace_unavailable(self):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_cancelled_project_workspace_unavailable(self):
        self.project.status = Project.Status.CANCELLED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_completed_workspace_is_read_only(self):
        start_project(
            project=self.project,
            user=self.owner,
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        # Refresh after lifecycle changes.
        self.project.refresh_from_db()

        access = get_workspace_access(
            self.project,
            self.member,
        )

        self.assertTrue(access["is_read_only"])
        self.assertFalse(access["can_update_tasks"])
        self.assertFalse(access["can_manage_tasks"])

    def test_owner_can_manage_active_workspace(self):
        access = require_workspace_owner(
            self.project,
            self.owner,
        )

        self.assertTrue(access["can_manage_tasks"])

    def test_member_cannot_manage_owner_tasks(self):
        with self.assertRaises(PermissionDenied):
            require_workspace_owner(
                self.project,
                self.member,
            )

    def test_member_can_use_writable_workspace(self):
        access = require_workspace_writable(
            self.project,
            self.member,
        )

        self.assertTrue(access["can_update_tasks"])

    def test_completed_workspace_rejects_writes(self):
        start_project(
            project=self.project,
            user=self.owner,
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        self.project.refresh_from_db()

        with self.assertRaises(PermissionDenied):
            require_workspace_writable(
                self.project,
                self.member,
            )

    def test_private_project_workspace_access_for_member(self):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.client.force_login(self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_private_project_workspace_blocks_outsider(self):
        self.project.is_public = False
        self.project.save(update_fields=["is_public"])

        self.client.force_login(self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_owner_membership_exists(self):
        self.assertTrue(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.owner,
                membership_role=ProjectMembership.MembershipRole.OWNER,
            ).exists()
        )
