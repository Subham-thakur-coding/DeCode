
"""
Integration tests for DeCode workspace resource management views.

TransactionTestCase is required because workspace file uploads
must begin outside an existing database transaction.

All uploaded test files use isolated temporary private storage.
"""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership

from ..models import WorkspaceResource
from ..storage import WorkspacePrivateStorage

from security.tests.approved_uploads import make_approved_upload


User = get_user_model()


class WorkspaceResourceViewTests(TransactionTestCase):
    """
    Integration tests for workspace resource management views.

    All uploaded test files use temporary private storage.

    TransactionTestCase avoids the automatic outer transaction
    created by Django TestCase, allowing upload requests to
    exercise the production transaction contract.
    """

    def setUp(self):
        self.temp_directory = TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temp_directory.name,
        )

        file_field = WorkspaceResource._meta.get_field("file")

        storage_patcher = patch.object(
            file_field,
            "storage",
            self.storage,
        )
        storage_patcher.start()
        self.addCleanup(storage_patcher.stop)

        self.owner = User.objects.create_user(
            email="resource-view-owner@example.com",
            password="TestPassword123!",
        )

        self.member = User.objects.create_user(
            email="resource-view-member@example.com",
            password="TestPassword123!",
        )

        self.outsider = User.objects.create_user(
            email="resource-view-outsider@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Resource View Project",
            slug="resource-view-project",
            summary="Testing resource management views",
            description="Resource integration tests",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=self.project,
            user=self.member,
            membership_role=(
                ProjectMembership.MembershipRole.MEMBER
            ),
        )

        controlled_security_scanner = patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_approved_upload,
        )
        controlled_security_scanner.start()
        self.addCleanup(controlled_security_scanner.stop)

    def url(self, name, **kwargs):
        return reverse(
            f"workspace:{name}",
            kwargs={
                "slug": self.project.slug,
                **kwargs,
            },
        )

    def upload(
        self,
        user=None,
        filename="notes.txt",
        content=b"Private DeCode notes",
    ):
        self.client.force_login(user or self.owner)

        return self.client.post(
            self.url("resource_upload"),
            {
                "title": "Project Notes",
                "description": "Shared workspace notes",
                "uploaded_file": SimpleUploadedFile(
                    filename,
                    content,
                    content_type="application/octet-stream",
                ),
            },
        )

    def add_link(self, user=None):
        self.client.force_login(user or self.owner)

        return self.client.post(
            self.url("resource_add_link"),
            {
                "title": "Django Documentation",
                "description": "Official documentation",
                "external_url": "https://docs.djangoproject.com/",
            },
        )

    def create_link(self):
        return WorkspaceResource.objects.create(
            project=self.project,
            uploaded_by=self.owner,
            title="Documentation",
            resource_type=WorkspaceResource.ResourceType.LINK,
            external_url="https://docs.djangoproject.com/",
        )

    # ======================================================
    # RESOURCE LIST
    # ======================================================

    def test_owner_can_view_resource_list(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            self.url("resource_list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/resource_list.html",
        )

    def test_member_can_view_resource_list(self):
        self.client.force_login(self.member)

        response = self.client.get(
            self.url("resource_list")
        )

        self.assertEqual(response.status_code, 200)

    def test_outsider_cannot_view_resource_list(self):
        self.client.force_login(self.outsider)

        response = self.client.get(
            self.url("resource_list")
        )

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_is_redirected(self):
        response = self.client.get(
            self.url("resource_list")
        )

        self.assertEqual(response.status_code, 302)

    # ======================================================
    # FILE UPLOAD
    # ======================================================

    def test_owner_can_open_upload_form(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            self.url("resource_upload")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/resource_form.html",
        )

    def test_owner_can_upload_valid_file(self):
        self.assertFalse(
            transaction.get_connection().in_atomic_block
        )

        response = self.upload()

        self.assertRedirects(
            response,
            self.url("resource_list"),
        )

        resource = WorkspaceResource.objects.get(
            title="Project Notes",
        )

        self.assertEqual(
            resource.resource_type,
            WorkspaceResource.ResourceType.FILE,
        )
        self.assertEqual(resource.uploaded_by, self.owner)
        self.assertEqual(
            resource.original_filename,
            "notes.txt",
        )
        self.assertTrue(
            self.storage.exists(resource.file.name)
        )

    def test_member_can_upload_valid_file(self):
        response = self.upload(user=self.member)

        self.assertEqual(response.status_code, 302)

        resource = WorkspaceResource.objects.get(
            title="Project Notes",
        )

        self.assertEqual(resource.uploaded_by, self.member)

    def test_outsider_cannot_upload(self):
        response = self.upload(user=self.outsider)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_invalid_extension_is_rejected(self):
        response = self.upload(
            filename="dangerous.exe",
            content=b"MZ" + b"\x00" * 20,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "This file type is not allowed.",
        )
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_fake_pdf_is_rejected(self):
        response = self.upload(
            filename="fake.pdf",
            content=b"This is not a PDF document.",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "The file is not a valid PDF.",
        )
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_oversized_file_is_rejected(self):
        response = self.upload(
            filename="large.txt",
            content=b"A" * (10 * 1024 * 1024 + 1),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "The file must not exceed 10 MB.",
        )
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    # ======================================================
    # EXTERNAL LINKS
    # ======================================================

    def test_owner_can_add_link(self):
        response = self.add_link()

        self.assertRedirects(
            response,
            self.url("resource_list"),
        )

        resource = WorkspaceResource.objects.get(
            title="Django Documentation",
        )

        self.assertEqual(
            resource.resource_type,
            WorkspaceResource.ResourceType.LINK,
        )

    def test_member_can_add_link(self):
        response = self.add_link(user=self.member)

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            WorkspaceResource.objects.filter(
                uploaded_by=self.member,
                resource_type=WorkspaceResource.ResourceType.LINK,
            ).exists()
        )

    def test_outsider_cannot_add_link(self):
        response = self.add_link(user=self.outsider)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_invalid_link_is_rejected(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.url("resource_add_link"),
            {
                "title": "Invalid Link",
                "external_url": "not-a-valid-url",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    # ======================================================
    # DELETION
    # ======================================================

    def test_owner_can_delete_resource(self):
        resource = self.create_link()

        self.client.force_login(self.owner)

        response = self.client.post(
            self.url(
                "resource_delete",
                resource_id=resource.pk,
            )
        )

        self.assertRedirects(
            response,
            self.url("resource_list"),
        )

        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

    def test_member_cannot_delete_resource(self):
        resource = self.create_link()

        self.client.force_login(self.member)

        response = self.client.post(
            self.url(
                "resource_delete",
                resource_id=resource.pk,
            )
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

    def test_delete_requires_post(self):
        resource = self.create_link()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.url(
                "resource_delete",
                resource_id=resource.pk,
            )
        )

        self.assertEqual(response.status_code, 405)
        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )

    # ======================================================
    # COMPLETED PROJECTS
    # ======================================================

    def test_completed_project_resources_remain_visible(self):
        self.create_link()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.member)

        response = self.client.get(
            self.url("resource_list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Read-only",
        )

    def test_completed_project_rejects_upload(self):
        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        response = self.upload()

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            WorkspaceResource.objects.count(),
            0,
        )

    def test_completed_project_rejects_new_link(self):
        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        response = self.add_link()

        self.assertEqual(response.status_code, 403)

    def test_completed_project_rejects_deletion(self):
        resource = self.create_link()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.post(
            self.url(
                "resource_delete",
                resource_id=resource.pk,
            )
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            WorkspaceResource.objects.filter(
                pk=resource.pk,
            ).exists()
        )
