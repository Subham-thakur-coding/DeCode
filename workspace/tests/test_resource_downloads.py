
"""
DeCode private workspace resource download tests.

Coverage:
- Owner and accepted-member downloads
- Authentication and authorization
- Completed-project access
- Cross-project resource isolation
- Missing files and invalid resource types
- Private storage URL restrictions
- Secure download response headers
- Appwrite API failure handling
- Local filesystem failure handling
- Storage failures never bypass authorization
- File deletion after transaction commit

All tests use isolated temporary filesystem storage.
No live Appwrite requests are made.

TransactionTestCase is required because workspace file uploads
must not begin inside an existing database transaction.
"""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase
from django.urls import reverse

from config.appwrite_client import AppwriteAPIError
from projects.models import Project, ProjectMembership

from ..models import WorkspaceResource
from ..resource_services import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
)
from ..storage import WorkspacePrivateStorage


User = get_user_model()


class WorkspaceResourceDownloadTests(TransactionTestCase):
    """
    Test private workspace downloads with isolated storage.

    No test files are written into the real private workspace
    directory or uploaded to Appwrite.

    TransactionTestCase allows real transaction commits and
    execution of transaction.on_commit callbacks.
    """

    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)

        self.storage = WorkspacePrivateStorage(
            location=self.temporary_directory.name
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
            email="download-owner@example.com",
            password="TestPassword123!",
        )

        self.member = User.objects.create_user(
            email="download-member@example.com",
            password="TestPassword123!",
        )

        self.outsider = User.objects.create_user(
            email="download-outsider@example.com",
            password="TestPassword123!",
        )

        self.project = Project.objects.create(
            owner=self.owner,
            title="Download Security Project",
            slug="download-security-project",
            summary="Testing secure downloads",
            description="Private resource download tests",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=self.project,
            user=self.member,
            membership_role=(
                ProjectMembership.MembershipRole.MEMBER
            ),
        )

        self.file_contents = (
            b"Private DeCode workspace document."
        )

        from unittest.mock import patch as scanner_patch
        from security.tests.approved_uploads import make_approved_upload

        controlled_security_scanner = scanner_patch(
            "workspace.upload_security.enforce_upload",
            side_effect=make_approved_upload,
        )

        controlled_security_scanner.start()
        self.addCleanup(controlled_security_scanner.stop)

    def create_file(self):
        uploaded_file = SimpleUploadedFile(
            "workspace-notes.txt",
            self.file_contents,
            content_type="text/plain",
        )

        return create_file_resource(
            project=self.project,
            user=self.owner,
            title="Workspace Notes",
            uploaded_file=uploaded_file,
        )

    def download_url(self, resource):
        return reverse(
            "workspace:resource_download",
            kwargs={
                "slug": self.project.slug,
                "resource_id": resource.pk,
            },
        )

    def read_download(self, response):
        """
        Consume a streaming response and close its handle.
        """
        try:
            return b"".join(response.streaming_content)
        finally:
            response.close()

    def assert_storage_unavailable(self, response):
        """
        Verify the storage outage response is safe.
        """
        self.assertEqual(
            response.status_code,
            503,
        )

        self.assertEqual(
            response["Cache-Control"],
            "private, no-store",
        )

        self.assertEqual(
            response["Retry-After"],
            "60",
        )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

        self.assertNotIn(
            "attachment",
            response.get("Content-Disposition", ""),
        )

        self.assertNotIn(
            b"Private DeCode workspace document.",
            response.content,
        )

        self.assertNotIn(
            b"Appwrite",
            response.content,
        )

    # ======================================================
    # SUCCESSFUL AUTHORIZED DOWNLOADS
    # ======================================================

    def test_owner_can_download_private_file(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)

        self.assertEqual(
            self.read_download(response),
            self.file_contents,
        )

    def test_member_can_download_private_file(self):
        resource = self.create_file()

        self.client.force_login(self.member)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self.read_download(response),
            self.file_contents,
        )

    def test_completed_project_file_remains_downloadable(self):
        resource = self.create_file()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.member)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self.read_download(response),
            self.file_contents,
        )

    # ======================================================
    # AUTHENTICATION AND AUTHORIZATION
    # ======================================================

    def test_outsider_cannot_download_private_file(self):
        resource = self.create_file()

        self.client.force_login(self.outsider)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_cannot_download(self):
        resource = self.create_file()

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 302)

    def test_resource_from_another_project_returns_404(self):
        resource = self.create_file()

        other_project = Project.objects.create(
            owner=self.owner,
            title="Other Download Project",
            slug="other-download-project",
            summary="Separate project",
            description="Another workspace",
            status=Project.Status.IN_PROGRESS,
        )

        self.client.force_login(self.owner)

        url = reverse(
            "workspace:resource_download",
            kwargs={
                "slug": other_project.slug,
                "resource_id": resource.pk,
            },
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    # ======================================================
    # MISSING AND NON-DOWNLOADABLE RESOURCES
    # ======================================================

    def test_link_resource_cannot_be_downloaded(self):
        resource = create_link_resource(
            project=self.project,
            user=self.owner,
            title="Documentation",
            external_url="https://docs.djangoproject.com/",
        )

        self.client.force_login(self.owner)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 404)

    def test_missing_stored_file_returns_404(self):
        resource = self.create_file()

        resource.file.storage.delete(
            resource.file.name
        )

        self.client.force_login(self.owner)

        response = self.client.get(
            self.download_url(resource)
        )

        self.assertEqual(response.status_code, 404)

    def test_appwrite_404_maps_to_missing_file(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        error = FileNotFoundError(
            "Appwrite file not found"
        )

        with patch.object(
            self.storage,
            "open",
            side_effect=error,
        ):
            response = self.client.get(
                self.download_url(resource)
            )

        self.assertEqual(
            response.status_code,
            404,
        )

    # ======================================================
    # PRIVATE FILE DELIVERY
    # ======================================================

    def test_private_file_has_no_public_url(self):
        resource = self.create_file()

        with self.assertRaises(ValueError):
            _ = resource.file.url

    def test_download_uses_attachment_headers(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.download_url(resource)
        )

        try:
            self.assertEqual(response.status_code, 200)

            self.assertIn(
                "attachment",
                response["Content-Disposition"],
            )

            self.assertIn(
                "workspace-notes.txt",
                response["Content-Disposition"],
            )

            self.assertEqual(
                response["X-Content-Type-Options"],
                "nosniff",
            )

            self.assertEqual(
                response["Cache-Control"],
                "private, no-store",
            )

            self.assertEqual(
                response["Content-Type"],
                "application/octet-stream",
            )

            self.assertEqual(
                response["Content-Security-Policy"],
                "sandbox",
            )

        finally:
            response.close()

    # ======================================================
    # APPWRITE STORAGE FAILURE HANDLING
    # ======================================================

    def test_appwrite_401_returns_503(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Unauthorized storage request",
                status_code=401,
            ),
        ):
            response = self.client.get(
                self.download_url(resource)
            )

        self.assert_storage_unavailable(response)

    def test_appwrite_500_returns_503(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Internal storage error",
                status_code=500,
            ),
        ):
            response = self.client.get(
                self.download_url(resource)
            )

        self.assert_storage_unavailable(response)

    def test_appwrite_503_returns_503(self):
        resource = self.create_file()

        self.client.force_login(self.member)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Storage service unavailable",
                status_code=503,
            ),
        ):
            response = self.client.get(
                self.download_url(resource)
            )

        self.assert_storage_unavailable(response)

    def test_local_storage_oserror_returns_503(self):
        resource = self.create_file()

        self.client.force_login(self.owner)

        with patch.object(
            self.storage,
            "open",
            side_effect=OSError(
                "Simulated local storage failure"
            ),
        ):
            response = self.client.get(
                self.download_url(resource)
            )

        self.assert_storage_unavailable(response)

    # ======================================================
    # SECURITY DURING STORAGE OUTAGES
    # ======================================================

    def test_outsider_still_denied_during_storage_outage(self):
        resource = self.create_file()

        self.client.force_login(self.outsider)

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Storage unavailable",
                status_code=503,
            ),
        ) as mocked_open:
            response = self.client.get(
                self.download_url(resource)
            )

        self.assertEqual(
            response.status_code,
            403,
        )

        mocked_open.assert_not_called()

    def test_anonymous_still_redirected_during_outage(self):
        resource = self.create_file()

        with patch.object(
            self.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Storage unavailable",
                status_code=503,
            ),
        ) as mocked_open:
            response = self.client.get(
                self.download_url(resource)
            )

        self.assertEqual(
            response.status_code,
            302,
        )

        mocked_open.assert_not_called()

    # ======================================================
    # FILE DELETION
    # ======================================================

    def test_owner_deletion_removes_file_after_commit(self):
        """
        Verify the real database commit boundary.

        The resource row is deleted inside the transaction,
        but its physical file remains until the transaction
        successfully commits and its on_commit callback runs.
        """

        resource = self.create_file()

        resource_id = resource.pk
        stored_name = resource.file.name

        self.assertTrue(
            self.storage.exists(stored_name)
        )

        self.assertFalse(
            transaction.get_connection().in_atomic_block
        )

        with transaction.atomic():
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

            # The physical file must remain available until
            # the outer transaction commits successfully.
            self.assertTrue(
                self.storage.exists(stored_name)
            )

        # The outer transaction has committed.
        # Django has now executed the registered callback.
        self.assertFalse(
            WorkspaceResource.objects.filter(
                pk=resource_id,
            ).exists()
        )

        self.assertFalse(
            self.storage.exists(stored_name)
        )
