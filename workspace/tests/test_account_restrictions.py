
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from moderation.models import AccountRestriction
from projects.models import Project, ProjectMembership

from workspace.models import (
    ProjectTask,
    WorkspaceResource,
)
from workspace.permissions import (
    require_workspace_access,
    require_workspace_owner,
    require_workspace_writable,
)
from workspace.resource_services import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
    get_project_resource,
    get_project_resources,
)
from workspace.services import (
    create_task,
    delete_task,
    get_project_tasks,
    update_task,
    update_task_status,
)


User = get_user_model()


class WorkspaceAccountRestrictionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-restriction-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="workspace-restriction-member@example.com",
            password="TestPassword123!",
        )

        cls.moderator = User.objects.create_user(
            email="workspace-restriction-moderator@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="workspace-restriction-other@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Workspace Restriction Test",
            slug="workspace-restriction-test",
            summary="Workspace moderation security tests.",
            description="Testing workspace restriction enforcement.",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=cls.project,
            user=cls.member,
            membership_role=(
                ProjectMembership.MembershipRole.MEMBER
            ),
        )

    def setUp(self):
        self.task = create_task(
            project=self.project,
            user=self.owner,
            title="Original Task",
            description="Original description.",
            priority=ProjectTask.Priority.MEDIUM,
            assigned_to=self.member,
        )

        self.link = create_link_resource(
            project=self.project,
            user=self.owner,
            title="Original Link",
            external_url="https://docs.djangoproject.com/",
        )

    def restrict(
        self,
        user=None,
        restriction_type=AccountRestriction.RestrictionType.PROJECTS,
        *,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user or self.owner,
            restriction_type=restriction_type,
            reason="Workspace moderation security test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.moderator if revoked else None,
        )

    def task_update(self):
        return update_task(
            task=self.task,
            user=self.owner,
            title="Changed Task",
            description="Changed description.",
            priority=ProjectTask.Priority.HIGH,
            assigned_to=self.member,
            due_date=None,
        )

    def create_link(self, user=None):
        return create_link_resource(
            project=self.project,
            user=user or self.owner,
            title="New Documentation",
            external_url="https://www.python.org/",
        )

    def test_projects_restriction_blocks_task_creation(self):
        self.restrict()

        before = ProjectTask.objects.count()

        with self.assertRaises(ValidationError):
            create_task(
                project=self.project,
                user=self.owner,
                title="Blocked Task",
            )

        self.assertEqual(ProjectTask.objects.count(), before)

    def test_platform_restriction_blocks_task_creation(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        before = ProjectTask.objects.count()

        with self.assertRaises(ValidationError):
            create_task(
                project=self.project,
                user=self.owner,
                title="Platform Blocked Task",
            )

        self.assertEqual(ProjectTask.objects.count(), before)

    def test_projects_restriction_blocks_task_update(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            self.task_update()

        self.task.refresh_from_db()

        self.assertEqual(self.task.title, "Original Task")
        self.assertEqual(
            self.task.description,
            "Original description.",
        )

    def test_projects_restriction_blocks_owner_task_status(self):
        self.restrict()

        original_status = self.task.status

        with self.assertRaises(ValidationError):
            update_task_status(
                task=self.task,
                user=self.owner,
                status=ProjectTask.Status.DONE,
            )

        self.task.refresh_from_db()
        self.assertEqual(self.task.status, original_status)

    def test_projects_restriction_blocks_member_task_status(self):
        self.restrict(user=self.member)

        original_status = self.task.status

        with self.assertRaises(ValidationError):
            update_task_status(
                task=self.task,
                user=self.member,
                status=ProjectTask.Status.DONE,
            )

        self.task.refresh_from_db()
        self.assertEqual(self.task.status, original_status)

    def test_projects_restriction_blocks_task_deletion(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            delete_task(
                task=self.task,
                user=self.owner,
            )

        self.assertTrue(
            ProjectTask.objects.filter(pk=self.task.pk).exists()
        )

    def test_projects_restriction_blocks_link_creation(self):
        self.restrict()

        before = WorkspaceResource.objects.count()

        with self.assertRaises(ValidationError):
            self.create_link()

        self.assertEqual(
            WorkspaceResource.objects.count(),
            before,
        )

    def test_projects_restriction_blocks_member_link_creation(self):
        self.restrict(user=self.member)

        before = WorkspaceResource.objects.count()

        with self.assertRaises(ValidationError):
            self.create_link(self.member)

        self.assertEqual(
            WorkspaceResource.objects.count(),
            before,
        )

    def test_projects_restriction_blocks_file_upload(self):
        self.restrict()

        uploaded_file = SimpleUploadedFile(
            "blocked.txt",
            b"This file must never be stored.",
            content_type="text/plain",
        )

        before = WorkspaceResource.objects.count()

        with patch(
            "workspace.services.resources.validate_workspace_file"
        ) as validate:
            with self.assertRaises(ValidationError):
                create_file_resource(
                    project=self.project,
                    user=self.owner,
                    title="Blocked File",
                    uploaded_file=uploaded_file,
                )

            validate.assert_not_called()

        self.assertEqual(
            WorkspaceResource.objects.count(),
            before,
        )

    def test_projects_restriction_blocks_resource_deletion(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            delete_project_resource(
                project=self.project,
                user=self.owner,
                resource_id=self.link.pk,
            )

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=self.link.pk,
            ).exists()
        )

    def test_platform_restriction_blocks_resource_deletion(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        with self.assertRaises(ValidationError):
            delete_project_resource(
                project=self.project,
                user=self.owner,
                resource_id=self.link.pk,
            )

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=self.link.pk,
            ).exists()
        )

    def test_restricted_owner_retains_workspace_read_access(self):
        self.restrict()

        access = require_workspace_access(
            self.project,
            self.owner,
        )

        self.assertTrue(access["is_owner"])

        tasks = get_project_tasks(
            project=self.project,
            user=self.owner,
        )

        self.assertTrue(
            tasks.filter(pk=self.task.pk).exists()
        )

        resources = get_project_resources(
            project=self.project,
            user=self.owner,
        )

        self.assertTrue(
            resources.filter(pk=self.link.pk).exists()
        )

        resource = get_project_resource(
            project=self.project,
            user=self.owner,
            resource_id=self.link.pk,
        )

        self.assertEqual(resource.pk, self.link.pk)

    def test_restricted_member_retains_workspace_read_access(self):
        self.restrict(user=self.member)

        access = require_workspace_access(
            self.project,
            self.member,
        )

        self.assertTrue(access["is_member"])

        tasks = get_project_tasks(
            project=self.project,
            user=self.member,
        )

        self.assertTrue(
            tasks.filter(pk=self.task.pk).exists()
        )

        resources = get_project_resources(
            project=self.project,
            user=self.member,
        )

        self.assertTrue(
            resources.filter(pk=self.link.pk).exists()
        )

    def test_restricted_owner_cannot_use_owner_permission(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            require_workspace_owner(
                self.project,
                self.owner,
            )

    def test_restricted_member_cannot_use_writable_permission(self):
        self.restrict(user=self.member)

        with self.assertRaises(ValidationError):
            require_workspace_writable(
                self.project,
                self.member,
            )

    def test_expired_restriction_allows_task_creation(self):
        self.restrict(
            expires_at=timezone.now() - timedelta(days=1),
        )

        task = create_task(
            project=self.project,
            user=self.owner,
            title="Allowed After Expiration",
        )

        self.assertIsNotNone(task.pk)

    def test_revoked_restriction_allows_task_creation(self):
        self.restrict(revoked=True)

        task = create_task(
            project=self.project,
            user=self.owner,
            title="Allowed After Revocation",
        )

        self.assertIsNotNone(task.pk)

    def test_chat_restriction_does_not_block_workspace(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.CHAT,
        )

        task = create_task(
            project=self.project,
            user=self.owner,
            title="Allowed With Chat Restriction",
        )

        self.assertIsNotNone(task.pk)

    def test_community_restriction_does_not_block_workspace(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
        )

        resource = self.create_link()

        self.assertIsNotNone(resource.pk)

    def test_restriction_does_not_affect_other_project_owner(self):
        self.restrict()

        other_project = Project.objects.create(
            owner=self.other_user,
            title="Unrestricted Workspace",
            slug="unrestricted-workspace-test",
            summary="Unrestricted owner test.",
            description="Other developer remains unrestricted.",
            status=Project.Status.IN_PROGRESS,
        )

        task = create_task(
            project=other_project,
            user=self.other_user,
            title="Allowed Task",
        )

        self.assertIsNotNone(task.pk)

    def test_restriction_preserves_existing_workspace_data(self):
        self.restrict()

        self.assertTrue(
            ProjectTask.objects.filter(
                pk=self.task.pk,
            ).exists()
        )

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=self.link.pk,
            ).exists()
        )
