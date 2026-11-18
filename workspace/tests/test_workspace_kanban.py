
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership
from workspace.models import ProjectTask


User = get_user_model()


class KanbanBoardTests(TestCase):
    """
    Integration tests for the DeCode Kanban board.

    Tests:
    - Authentication
    - Owner access
    - Accepted member access
    - Outsider restrictions
    - Project lifecycle permissions
    - Task grouping
    - Read-only completed workspaces
    """

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="kanban-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="kanban-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="kanban-outsider@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Kanban Security Project",
            slug="kanban-security-project",
            summary="Kanban integration testing.",
            description="Testing workspace board permissions.",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=cls.project,
            user=cls.member,
            membership_role="MEMBER",
        )

        cls.todo_task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            assigned_to=cls.member,
            title="Create API",
            status=ProjectTask.Status.TODO,
        )

        cls.progress_task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            assigned_to=cls.member,
            title="Build Frontend",
            status=ProjectTask.Status.IN_PROGRESS,
        )

        cls.review_task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            title="Review Pull Request",
            status=ProjectTask.Status.IN_REVIEW,
        )

        cls.done_task = ProjectTask.objects.create(
            project=cls.project,
            created_by=cls.owner,
            title="Configure Database",
            status=ProjectTask.Status.DONE,
        )

        cls.board_url = reverse(
            "workspace:kanban_board",
            kwargs={"slug": cls.project.slug},
        )

    def test_owner_can_open_kanban_board(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/kanban.html",
        )

    def test_member_can_open_kanban_board(self):
        self.client.force_login(self.member)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 200)

    def test_outsider_cannot_open_kanban_board(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_redirected_to_login(self):
        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_board_displays_all_four_status_columns(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 200)

        titles = [
            lane["title"]
            for lane in response.context["lanes"]
        ]

        self.assertEqual(
            titles,
            [
                "To Do",
                "In Progress",
                "In Review",
                "Done",
            ],
        )

    def test_tasks_are_grouped_correctly(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 200)

        lanes = {
            lane["title"]: lane["tasks"]
            for lane in response.context["lanes"]
        }

        self.assertIn(
            self.todo_task,
            lanes["To Do"],
        )

        self.assertIn(
            self.progress_task,
            lanes["In Progress"],
        )

        self.assertIn(
            self.review_task,
            lanes["In Review"],
        )

        self.assertIn(
            self.done_task,
            lanes["Done"],
        )

    def test_total_task_count_is_correct(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(
            response.context["task_counts"]["total"],
            4,
        )

        self.assertEqual(
            response.context["task_counts"]["done"],
            1,
        )

    def test_completed_project_board_is_read_only(self):
        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["is_read_only"]
        )

        self.assertFalse(
            response.context["can_manage_tasks"]
        )

        self.assertFalse(
            response.context["can_update_tasks"]
        )

    def test_draft_project_board_is_forbidden(self):
        self.project.status = Project.Status.DRAFT
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 403)

    def test_cancelled_project_board_is_forbidden(self):
        self.project.status = Project.Status.CANCELLED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertEqual(response.status_code, 403)

    def test_nonexistent_project_returns_404(self):
        self.client.force_login(self.owner)

        url = reverse(
            "workspace:kanban_board",
            kwargs={"slug": "missing-kanban-project"},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_owner_has_task_management_permission(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.board_url)

        self.assertTrue(
            response.context["can_manage_tasks"]
        )

        self.assertTrue(
            response.context["can_update_tasks"]
        )

    def test_member_cannot_manage_task_details(self):
        self.client.force_login(self.member)

        response = self.client.get(self.board_url)

        self.assertFalse(
            response.context["can_manage_tasks"]
        )

        self.assertTrue(
            response.context["can_update_tasks"]
        )
