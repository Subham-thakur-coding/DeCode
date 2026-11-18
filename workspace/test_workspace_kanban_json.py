
import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership
from workspace.models import ProjectTask


User = get_user_model()


class KanbanJSONEndpointTests(TestCase):
    """
    Security and integration tests for the Kanban
    drag-and-drop JSON status endpoint.
    """

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="json-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="json-member@example.com",
            password="TestPassword123!",
        )
        cls.other_member = User.objects.create_user(
            email="json-other@example.com",
            password="TestPassword123!",
        )
        cls.outsider = User.objects.create_user(
            email="json-outsider@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Kanban JSON Security Project",
            slug="kanban-json-security-project",
            summary="JSON endpoint integration testing.",
            description="Testing secure Kanban task updates.",
            status=Project.Status.IN_PROGRESS,
        )

        # The owner membership is automatically created.
        for user in (cls.member, cls.other_member):
            ProjectMembership.objects.create(
                project=cls.project,
                user=user,
                membership_role="MEMBER",
            )

        cls.task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            assigned_to=cls.member,
            title="Build Secure API",
            status=ProjectTask.Status.TODO,
        )

        cls.unassigned_task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            title="Unassigned Task",
            status=ProjectTask.Status.TODO,
        )

        cls.status_url = reverse(
            "workspace:task_status_json",
            kwargs={
                "slug": cls.project.slug,
                "task_id": cls.task.pk,
            },
        )

    def post_status(self, status, *, url=None):
        return self.client.post(
            url or self.status_url,
            data=json.dumps({"status": status}),
            content_type="application/json",
        )

    def test_owner_can_update_task_status(self):
        self.client.force_login(self.owner)

        response = self.post_status(
            ProjectTask.Status.IN_PROGRESS
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.IN_PROGRESS,
        )

    def test_assigned_member_can_update_task(self):
        self.client.force_login(self.member)

        response = self.post_status(
            ProjectTask.Status.IN_REVIEW
        )

        self.assertEqual(response.status_code, 200)

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.IN_REVIEW,
        )

    def test_other_member_cannot_update_task(self):
        self.client.force_login(self.other_member)

        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 403)

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )

    def test_outsider_cannot_update_task(self):
        self.client.force_login(self.outsider)

        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_redirected(self):
        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_invalid_status_returns_400(self):
        self.client.force_login(self.owner)

        response = self.post_status("INVALID")

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["ok"])

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )

    def test_malformed_json_returns_400(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.status_url,
            data='{"status":',
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_json_array_returns_400(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.status_url,
            data=json.dumps(["DONE"]),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_wrong_content_type_returns_415(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.status_url,
            data={"status": "DONE"},
        )

        self.assertEqual(response.status_code, 415)

    def test_get_request_returns_405(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, 405)

    def test_completed_project_rejects_update(self):
        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 403)

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )

    def test_draft_project_rejects_update(self):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 403)

    def test_cross_project_task_returns_404(self):
        other_project = Project.objects.create(
            owner=self.owner,
            title="Other JSON Project",
            slug="other-json-project",
            summary="Separate project.",
            description="Cross-project security.",
            status=Project.Status.IN_PROGRESS,
        )

        other_task = ProjectTask.objects.create(
            project=other_project,
            created_by=self.owner,
            title="Protected Task",
        )

        wrong_url = reverse(
            "workspace:task_status_json",
            kwargs={
                "slug": self.project.slug,
                "task_id": other_task.pk,
            },
        )

        self.client.force_login(self.owner)

        response = self.post_status(
            ProjectTask.Status.DONE,
            url=wrong_url,
        )

        self.assertEqual(response.status_code, 404)

        other_task.refresh_from_db()
        self.assertEqual(
            other_task.status,
            ProjectTask.Status.TODO,
        )

    def test_marking_done_sets_completion_time(self):
        self.client.force_login(self.owner)

        response = self.post_status(
            ProjectTask.Status.DONE
        )

        self.assertEqual(response.status_code, 200)

        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.completed_at)

    def test_reopening_task_clears_completion_time(self):
        self.client.force_login(self.owner)

        self.post_status(ProjectTask.Status.DONE)
        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.completed_at)

        response = self.post_status(
            ProjectTask.Status.IN_PROGRESS
        )

        self.assertEqual(response.status_code, 200)

        self.task.refresh_from_db()
        self.assertIsNone(self.task.completed_at)

    def test_owner_can_update_unassigned_task(self):
        self.client.force_login(self.owner)

        url = reverse(
            "workspace:task_status_json",
            kwargs={
                "slug": self.project.slug,
                "task_id": self.unassigned_task.pk,
            },
        )

        response = self.post_status(
            ProjectTask.Status.DONE,
            url=url,
        )

        self.assertEqual(response.status_code, 200)

    def test_member_cannot_update_unassigned_task(self):
        self.client.force_login(self.member)

        url = reverse(
            "workspace:task_status_json",
            kwargs={
                "slug": self.project.slug,
                "task_id": self.unassigned_task.pk,
            },
        )

        response = self.post_status(
            ProjectTask.Status.DONE,
            url=url,
        )

        self.assertEqual(response.status_code, 403)

    def test_csrf_token_is_required(self):
        """
        Django's default test client bypasses CSRF checks.
        This client explicitly enables CSRF enforcement.
        """
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)

        response = csrf_client.post(
            self.status_url,
            data=json.dumps({
                "status": ProjectTask.Status.DONE,
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )
