
"""
Security tests for DeCode workspace resources.

Coverage:
- Resource creation and listing permissions
- Owner, member, and outsider authorization
- Resource access and project isolation
- Resource deletion permissions
- Completed-project read-only behavior
- File upload authorization
- File type and content validation

TransactionTestCase ensures file upload authorization is tested
outside Django TestCase's automatic database transaction.
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import Http404
from django.test import TransactionTestCase

from projects.models import Project, ProjectMembership

from ..file_validation import validate_workspace_file
from ..models import WorkspaceResource
from ..resource_services import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
    get_project_resource,
    get_project_resources,
)


User = get_user_model()


class WorkspaceResourceSecurityTests(TransactionTestCase):
    """
    Security tests for workspace resource operations.

    Fixtures are created per test because TransactionTestCase
    does not provide TestCase.setUpTestData().
    """

    def setUp(self):
        self.owner = User.objects.create_user(
            email="resource-owner@example.com",
            password="TestPassword123!",
        )

        self.member = User.objects.create_user(
            email="resource-member@example.com",
            password="TestPassword123!",
        )

        self.outsider = User.objects.create_user(
            email="resource-outsider@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Resource Security Project",
            slug="resource-security-project",
            summary="Resource security tests",
            description="Testing private workspace resources",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=self.project,
            user=self.member,
            membership_role=(
                ProjectMembership.MembershipRole.MEMBER
            ),
        )

    def create_link(self, user=None):
        return create_link_resource(
            project=self.project,
            user=user or self.owner,
            title="Django Documentation",
            external_url="https://docs.djangoproject.com/",
        )

    # ======================================================
    # RESOURCE CREATION
    # ======================================================

    def test_owner_can_create_link(self):
        resource = self.create_link()

        self.assertEqual(
            resource.resource_type,
            WorkspaceResource.ResourceType.LINK,
        )

        self.assertEqual(
            resource.uploaded_by,
            self.owner,
        )

    def test_member_can_create_link(self):
        resource = self.create_link(self.member)

        self.assertEqual(
            resource.uploaded_by,
            self.member,
        )

    def test_outsider_cannot_create_link(self):
        with self.assertRaises(PermissionDenied):
            self.create_link(self.outsider)

        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    # ======================================================
    # RESOURCE LISTING
    # ======================================================

    def test_owner_can_list_resources(self):
        self.create_link()

        resources = get_project_resources(
            project=self.project,
            user=self.owner,
        )

        self.assertEqual(resources.count(), 1)

    def test_member_can_list_resources(self):
        self.create_link()

        resources = get_project_resources(
            project=self.project,
            user=self.member,
        )

        self.assertEqual(resources.count(), 1)

    def test_outsider_cannot_list_resources(self):
        with self.assertRaises(PermissionDenied):
            get_project_resources(
                project=self.project,
                user=self.outsider,
            )

    # ======================================================
    # RESOURCE ACCESS
    # ======================================================

    def test_member_can_read_resource(self):
        resource = self.create_link()

        result = get_project_resource(
            project=self.project,
            user=self.member,
            resource_id=resource.pk,
        )

        self.assertEqual(result.pk, resource.pk)

    def test_outsider_cannot_read_resource(self):
        resource = self.create_link()

        with self.assertRaises(PermissionDenied):
            get_project_resource(
                project=self.project,
                user=self.outsider,
                resource_id=resource.pk,
            )

    def test_missing_resource_returns_404(self):
        with self.assertRaises(Http404):
            get_project_resource(
                project=self.project,
                user=self.owner,
                resource_id=999999,
            )

    def test_other_project_resource_returns_404(self):
        resource = self.create_link()

        other_project = Project.objects.create(
            owner=self.owner,
            title="Another Resource Project",
            slug="another-resource-project",
            summary="Another project",
            description="Separate workspace",
            status=Project.Status.IN_PROGRESS,
        )

        with self.assertRaises(Http404):
            get_project_resource(
                project=other_project,
                user=self.owner,
                resource_id=resource.pk,
            )

    # ======================================================
    # RESOURCE DELETION
    # ======================================================

    def test_owner_can_delete_link(self):
        resource = self.create_link()

        resource_id = resource.pk

        delete_project_resource(
            project=self.project,
            user=self.owner,
            resource_id=resource_id,
        )

        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource_id,
            ).exists()
        )

    def test_member_cannot_delete_link(self):
        resource = self.create_link()

        with self.assertRaises(PermissionDenied):
            delete_project_resource(
                project=self.project,
                user=self.member,
                resource_id=resource.pk,
            )

        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

    def test_outsider_cannot_delete_link(self):
        resource = self.create_link()

        with self.assertRaises(PermissionDenied):
            delete_project_resource(
                project=self.project,
                user=self.outsider,
                resource_id=resource.pk,
            )

    # ======================================================
    # COMPLETED PROJECTS
    # ======================================================

    def test_completed_project_is_read_only(self):
        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        with self.assertRaises(PermissionDenied):
            self.create_link()

        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_completed_project_history_is_readable(self):
        resource = self.create_link()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        result = get_project_resource(
            project=self.project,
            user=self.member,
            resource_id=resource.pk,
        )

        self.assertEqual(result.pk, resource.pk)

    # ======================================================
    # EXTERNAL URL VALIDATION
    # ======================================================

    def test_invalid_external_url_rejected(self):
        with self.assertRaises(ValidationError):
            create_link_resource(
                project=self.project,
                user=self.owner,
                title="Invalid URL",
                external_url="not-a-valid-url",
            )

    # ======================================================
    # FILE UPLOAD AUTHORIZATION
    # ======================================================

    def test_file_upload_rejects_outsider(self):
        uploaded_file = SimpleUploadedFile(
            "notes.txt",
            b"Private workspace notes",
            content_type="text/plain",
        )

        self.assertFalse(
            transaction.get_connection().in_atomic_block
        )

        with self.assertRaises(PermissionDenied):
            create_file_resource(
                project=self.project,
                user=self.outsider,
                title="Private Notes",
                uploaded_file=uploaded_file,
            )

        self.assertFalse(
            WorkspaceResource.objects.exists()
        )

    # ======================================================
    # FILE VALIDATION
    # ======================================================

    def test_file_validation_rejects_executable(self):
        uploaded_file = SimpleUploadedFile(
            "malware.exe",
            b"MZ" + b"\x00" * 100,
        )

        with self.assertRaises(ValidationError):
            validate_workspace_file(uploaded_file)

    def test_file_validation_rejects_fake_pdf(self):
        uploaded_file = SimpleUploadedFile(
            "fake.pdf",
            b"This is not a real PDF.",
        )

        with self.assertRaises(ValidationError):
            validate_workspace_file(uploaded_file)

    def test_file_validation_accepts_text(self):
        uploaded_file = SimpleUploadedFile(
            "notes.txt",
            b"Hello from DeCode workspace.",
        )

        validate_workspace_file(uploaded_file)

    def test_file_validation_rejects_empty_file(self):
        uploaded_file = SimpleUploadedFile(
            "empty.txt",
            b"",
        )

        with self.assertRaises(ValidationError):
            validate_workspace_file(uploaded_file)
