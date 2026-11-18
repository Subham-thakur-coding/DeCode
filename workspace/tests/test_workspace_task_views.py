
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from projects.services import (
    accept_application,
    apply_to_project,
    complete_project,
    create_project,
    create_project_role,
    publish_project,
    start_project,
)

from workspace.models import ProjectTask
from workspace.services import create_task


User = get_user_model()


class WorkspaceTaskViewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="http-task-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="http-task-member@example.com",
            password="TestPassword123!",
        )

        cls.other_member = User.objects.create_user(
            email="http-task-other@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="http-task-outsider@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = self.make_project(
            owner=self.owner,
            title="HTTP Task Test Project",
        )

        self.add_member(self.project, self.member)
        self.add_member(self.project, self.other_member)

        self.task = create_task(
            project=self.project,
            user=self.owner,
            title="Build API",
            description="Create secure endpoints.",
            priority=ProjectTask.Priority.MEDIUM,
            assigned_to=self.member,
        )

        self.dashboard_url = reverse(
            "workspace:dashboard",
            kwargs={"slug": self.project.slug},
        )

        self.create_url = reverse(
            "workspace:task_create",
            kwargs={"slug": self.project.slug},
        )

        self.edit_url = reverse(
            "workspace:task_edit",
            kwargs={
                "slug": self.project.slug,
                "task_id": self.task.pk,
            },
        )

        self.status_url = reverse(
            "workspace:task_change_status",
            kwargs={
                "slug": self.project.slug,
                "task_id": self.task.pk,
            },
        )

        self.delete_url = reverse(
            "workspace:task_delete",
            kwargs={
                "slug": self.project.slug,
                "task_id": self.task.pk,
            },
        )

    def make_project(self, *, owner, title):
        project = create_project(
            owner=owner,
            title=title,
            summary="Testing HTTP task permissions.",
            description="Workspace integration testing.",
        )

        create_project_role(
            project=project,
            user=owner,
            title="Developer",
            positions=5,
        )

        publish_project(
            project=project,
            user=owner,
        )

        project.refresh_from_db()
        return project

    def add_member(self, project, user):
        role = project.roles.first()

        application = apply_to_project(
            project=project,
            applicant=user,
            role=role,
        )

        accept_application(
            application=application,
            reviewer=project.owner,
        )

    def valid_task_data(self, **overrides):
        data = {
            "title": "Updated API Task",
            "description": "Updated task description.",
            "priority": ProjectTask.Priority.HIGH,
            "assigned_to": str(self.member.pk),
            "due_date": "",
        }

        data.update(overrides)
        return data

    def finish_project(self):
        start_project(
            project=self.project,
            user=self.owner,
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        self.project.refresh_from_db()

    # --------------------------------------------------
    # Dashboard access
    # --------------------------------------------------

    def test_owner_can_open_dashboard(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.task.title)

    def test_member_can_open_dashboard(self):
        self.client.force_login(self.member)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.task.title)

    def test_outsider_cannot_open_dashboard(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 403)

    # --------------------------------------------------
    # Authentication
    # --------------------------------------------------

    def test_anonymous_user_redirected_from_create(self):
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_anonymous_user_redirected_from_edit(self):
        response = self.client.get(self.edit_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_anonymous_user_redirected_from_status(self):
        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_anonymous_user_redirected_from_delete(self):
        response = self.client.post(self.delete_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    # --------------------------------------------------
    # Create task
    # --------------------------------------------------

    def test_owner_can_open_create_form(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/task_form.html",
        )

    def test_owner_can_create_task(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.create_url,
            self.valid_task_data(
                title="New Secure Task",
            ),
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.assertTrue(
            ProjectTask.objects.filter(
                project=self.project,
                title="New Secure Task",
            ).exists()
        )

    def test_member_cannot_create_task(self):
        self.client.force_login(self.member)

        response = self.client.post(
            self.create_url,
            self.valid_task_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_outsider_cannot_create_task(self):
        self.client.force_login(self.outsider)

        response = self.client.post(
            self.create_url,
            self.valid_task_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_assignee_is_rejected(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.create_url,
            self.valid_task_data(
                assigned_to=str(self.outsider.pk),
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            ProjectTask.objects.filter(
                title="Updated API Task",
                project=self.project,
            ).exists()
        )

        self.assertTrue(response.context["form"].errors)

    # --------------------------------------------------
    # Edit task
    # --------------------------------------------------

    def test_owner_can_open_edit_form(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.edit_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/task_form.html",
        )

    def test_owner_can_edit_task(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.edit_url,
            self.valid_task_data(
                title="Edited Secure Task",
            ),
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.task.refresh_from_db()

        self.assertEqual(
            self.task.title,
            "Edited Secure Task",
        )

    def test_member_cannot_edit_task(self):
        self.client.force_login(self.member)

        response = self.client.post(
            self.edit_url,
            self.valid_task_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_outsider_cannot_edit_task(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.edit_url)

        self.assertEqual(response.status_code, 403)

    # --------------------------------------------------
    # Status changes
    # --------------------------------------------------

    def test_owner_can_change_status(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.IN_PROGRESS},
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.task.refresh_from_db()

        self.assertEqual(
            self.task.status,
            ProjectTask.Status.IN_PROGRESS,
        )

    def test_assigned_member_can_change_status(self):
        self.client.force_login(self.member)

        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.task.refresh_from_db()

        self.assertEqual(
            self.task.status,
            ProjectTask.Status.DONE,
        )

        self.assertIsNotNone(
            self.task.completed_at,
        )

    def test_other_member_cannot_change_status(self):
        self.client.force_login(self.other_member)

        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertEqual(response.status_code, 403)

        self.task.refresh_from_db()

        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )

    def test_outsider_cannot_change_status(self):
        self.client.force_login(self.outsider)

        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_status_is_rejected(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.status_url,
            {"status": "INVALID_STATUS"},
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.task.refresh_from_db()

        self.assertEqual(
            self.task.status,
            ProjectTask.Status.TODO,
        )

    def test_get_request_cannot_change_status(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, 405)

    # --------------------------------------------------
    # Delete task
    # --------------------------------------------------

    def test_owner_can_open_delete_confirmation(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.delete_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "workspace/task_confirm_delete.html",
        )

        self.assertTrue(
            ProjectTask.objects.filter(
                pk=self.task.pk,
            ).exists()
        )

    def test_owner_can_delete_task(self):
        self.client.force_login(self.owner)

        task_id = self.task.pk

        response = self.client.post(self.delete_url)

        self.assertRedirects(
            response,
            self.dashboard_url,
        )

        self.assertFalse(
            ProjectTask.objects.filter(
                pk=task_id,
            ).exists()
        )

    def test_member_cannot_delete_task(self):
        self.client.force_login(self.member)

        response = self.client.post(self.delete_url)

        self.assertEqual(response.status_code, 403)

        self.assertTrue(
            ProjectTask.objects.filter(
                pk=self.task.pk,
            ).exists()
        )

    def test_get_request_does_not_delete_task(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.delete_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            ProjectTask.objects.filter(
                pk=self.task.pk,
            ).exists()
        )

    # --------------------------------------------------
    # Completed project
    # --------------------------------------------------

    def test_completed_project_blocks_create(self):
        self.finish_project()
        self.client.force_login(self.owner)

        response = self.client.post(
            self.create_url,
            self.valid_task_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_completed_project_blocks_edit(self):
        self.finish_project()
        self.client.force_login(self.owner)

        response = self.client.post(
            self.edit_url,
            self.valid_task_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_completed_project_blocks_status_change(self):
        self.finish_project()
        self.client.force_login(self.member)

        response = self.client.post(
            self.status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertEqual(response.status_code, 403)

    def test_completed_project_blocks_delete(self):
        self.finish_project()
        self.client.force_login(self.owner)

        response = self.client.post(self.delete_url)

        self.assertEqual(response.status_code, 403)

    def test_completed_project_allows_read_only_dashboard(self):
        self.finish_project()
        self.client.force_login(self.member)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_read_only"])

    # --------------------------------------------------
    # Cross-project security
    # --------------------------------------------------

    def test_task_from_other_project_returns_404(self):
        other_project = self.make_project(
            owner=self.owner,
            title="Another HTTP Task Project",
        )

        other_task = create_task(
            project=other_project,
            user=self.owner,
            title="Other Project Task",
        )

        self.client.force_login(self.owner)

        wrong_edit_url = reverse(
            "workspace:task_edit",
            kwargs={
                "slug": self.project.slug,
                "task_id": other_task.pk,
            },
        )

        response = self.client.get(wrong_edit_url)

        self.assertEqual(response.status_code, 404)

    def test_cross_project_status_change_returns_404(self):
        other_project = self.make_project(
            owner=self.owner,
            title="Cross Project Status Test",
        )

        other_task = create_task(
            project=other_project,
            user=self.owner,
            title="Protected Other Task",
        )

        self.client.force_login(self.owner)

        wrong_status_url = reverse(
            "workspace:task_change_status",
            kwargs={
                "slug": self.project.slug,
                "task_id": other_task.pk,
            },
        )

        response = self.client.post(
            wrong_status_url,
            {"status": ProjectTask.Status.DONE},
        )

        self.assertEqual(response.status_code, 404)

        other_task.refresh_from_db()

        self.assertEqual(
            other_task.status,
            ProjectTask.Status.TODO,
        )
