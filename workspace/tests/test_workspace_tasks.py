
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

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
from workspace.services import (
    create_task,
    delete_task,
    get_project_tasks,
    update_task,
    update_task_status,
)


User = get_user_model()


class WorkspaceTaskTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-member@example.com",
            password="TestPassword123!",
        )
        cls.other_member = User.objects.create_user(
            email="task-other-member@example.com",
            password="TestPassword123!",
        )
        cls.outsider = User.objects.create_user(
            email="task-outsider@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="Task Management Test Project",
            summary="Testing workspace tasks.",
            description="A collaborative development project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Developer",
            positions=3,
        )

        publish_project(
            project=self.project,
            user=self.owner,
        )
        self.project.refresh_from_db()

        for user in (self.member, self.other_member):
            application = apply_to_project(
                project=self.project,
                applicant=user,
                role=self.role,
            )
            accept_application(
                application=application,
                reviewer=self.owner,
            )

    def make_task(self, assigned_to=None):
        return create_task(
            project=self.project,
            user=self.owner,
            title="Build API endpoints",
            description="Implement Django REST endpoints.",
            assigned_to=assigned_to,
        )

    def complete_project(self):
        start_project(
            project=self.project,
            user=self.owner,
        )
        complete_project(
            project=self.project,
            user=self.owner,
        )
        self.project.refresh_from_db()

    def test_owner_can_create_task(self):
        task = self.make_task()

        self.assertEqual(task.project_id, self.project.pk)
        self.assertEqual(task.created_by_id, self.owner.pk)
        self.assertEqual(task.status, ProjectTask.Status.TODO)

    def test_member_cannot_create_task(self):
        with self.assertRaises(PermissionDenied):
            create_task(
                project=self.project,
                user=self.member,
                title="Unauthorized task",
            )

    def test_outsider_cannot_create_task(self):
        with self.assertRaises(PermissionDenied):
            create_task(
                project=self.project,
                user=self.outsider,
                title="Unauthorized task",
            )

    def test_owner_can_assign_member(self):
        task = self.make_task(assigned_to=self.member)
        self.assertEqual(task.assigned_to_id, self.member.pk)

    def test_owner_cannot_assign_outsider(self):
        with self.assertRaises(ValidationError):
            self.make_task(assigned_to=self.outsider)

    def test_owner_can_edit_task(self):
        task = self.make_task()

        updated = update_task(
            task=task,
            user=self.owner,
            title="Updated API task",
            description="Updated description",
            priority=ProjectTask.Priority.HIGH,
            assigned_to=self.member,
            due_date=None,
        )

        self.assertEqual(updated.title, "Updated API task")
        self.assertEqual(updated.assigned_to_id, self.member.pk)
        self.assertEqual(updated.priority, ProjectTask.Priority.HIGH)

    def test_member_cannot_edit_task_details(self):
        task = self.make_task(assigned_to=self.member)

        with self.assertRaises(PermissionDenied):
            update_task(
                task=task,
                user=self.member,
                title="Unauthorized edit",
                description="Changed",
                priority=ProjectTask.Priority.URGENT,
                assigned_to=self.member,
                due_date=None,
            )

    def test_owner_can_update_any_task_status(self):
        task = self.make_task(assigned_to=self.member)

        updated = update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.IN_PROGRESS,
        )

        self.assertEqual(
            updated.status,
            ProjectTask.Status.IN_PROGRESS,
        )

    def test_assigned_member_can_update_status(self):
        task = self.make_task(assigned_to=self.member)

        updated = update_task_status(
            task=task,
            user=self.member,
            status=ProjectTask.Status.IN_REVIEW,
        )

        self.assertEqual(
            updated.status,
            ProjectTask.Status.IN_REVIEW,
        )

    def test_other_member_cannot_update_status(self):
        task = self.make_task(assigned_to=self.member)

        with self.assertRaises(PermissionDenied):
            update_task_status(
                task=task,
                user=self.other_member,
                status=ProjectTask.Status.DONE,
            )

    def test_unassigned_member_cannot_update_status(self):
        task = self.make_task()

        with self.assertRaises(PermissionDenied):
            update_task_status(
                task=task,
                user=self.member,
                status=ProjectTask.Status.DONE,
            )

    def test_invalid_status_is_rejected(self):
        task = self.make_task()

        with self.assertRaises(ValidationError):
            update_task_status(
                task=task,
                user=self.owner,
                status="INVALID",
            )

    def test_done_task_has_completion_timestamp(self):
        task = self.make_task(assigned_to=self.member)

        updated = update_task_status(
            task=task,
            user=self.member,
            status=ProjectTask.Status.DONE,
        )

        self.assertIsNotNone(updated.completed_at)

    def test_reopening_task_clears_completion_timestamp(self):
        task = self.make_task()

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.DONE,
        )

        reopened = update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.TODO,
        )

        self.assertIsNone(reopened.completed_at)

    def test_owner_can_delete_task(self):
        task = self.make_task()
        task_id = task.pk

        delete_task(task=task, user=self.owner)

        self.assertFalse(
            ProjectTask.objects.filter(pk=task_id).exists()
        )

    def test_member_cannot_delete_task(self):
        task = self.make_task(assigned_to=self.member)

        with self.assertRaises(PermissionDenied):
            delete_task(task=task, user=self.member)

    def test_member_can_view_project_tasks(self):
        task = self.make_task(assigned_to=self.member)

        tasks = get_project_tasks(
            project=self.project,
            user=self.member,
        )

        self.assertIn(task, tasks)

    def test_outsider_cannot_view_project_tasks(self):
        self.make_task()

        with self.assertRaises(PermissionDenied):
            get_project_tasks(
                project=self.project,
                user=self.outsider,
            )

    def test_completed_project_blocks_task_creation(self):
        self.complete_project()

        with self.assertRaises(PermissionDenied):
            self.make_task()

    def test_completed_project_blocks_status_updates(self):
        task = self.make_task(assigned_to=self.member)
        self.complete_project()

        with self.assertRaises(PermissionDenied):
            update_task_status(
                task=task,
                user=self.member,
                status=ProjectTask.Status.DONE,
            )

    def test_completed_project_blocks_deletion(self):
        task = self.make_task()
        self.complete_project()

        with self.assertRaises(PermissionDenied):
            delete_task(task=task, user=self.owner)

    def test_completed_project_allows_reading_tasks(self):
        task = self.make_task(assigned_to=self.member)
        self.complete_project()

        tasks = get_project_tasks(
            project=self.project,
            user=self.member,
        )

        self.assertIn(task, tasks)
