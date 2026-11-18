
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from projects.models import Project, ProjectMembership
from workspace.models import ProjectActivity, ProjectTask
from workspace.services import (
    create_task,
    delete_task,
    get_project_activities,
    update_task,
    update_task_status,
)


User = get_user_model()


class WorkspaceActivityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="activity-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="activity-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="activity-outsider@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Activity Test Project",
            slug="activity-test-project",
            summary="Workspace activity testing.",
            description="Testing persistent activity history.",
            status=Project.Status.IN_PROGRESS,
        )

        # Owner membership is created automatically.
        ProjectMembership.objects.create(
            project=cls.project,
            user=cls.member,
            membership_role=ProjectMembership.MembershipRole.MEMBER,
        )

    def make_task(self, *, assigned_to=None):
        return create_task(
            project=self.project,
            user=self.owner,
            title="Test Activity Task",
            description="Original description",
            priority=ProjectTask.Priority.MEDIUM,
            assigned_to=assigned_to,
        )

    def edit_task(self, task, **changes):
        data = {
            "title": task.title,
            "description": task.description,
            "priority": task.priority,
            "assigned_to": task.assigned_to,
            "due_date": task.due_date,
        }
        data.update(changes)

        return update_task(
            task=task,
            user=self.owner,
            **data,
        )

    def test_create_task_records_activity(self):
        task = self.make_task()

        activity = ProjectActivity.objects.get(
            task_id_snapshot=task.pk,
            action=ProjectActivity.Action.TASK_CREATED,
        )

        self.assertEqual(activity.project, self.project)
        self.assertEqual(activity.actor, self.owner)
        self.assertEqual(activity.task_title, task.title)

    def test_create_assigned_task_records_assignment(self):
        task = self.make_task(assigned_to=self.member)

        actions = list(
            ProjectActivity.objects.filter(
                task=task,
            ).values_list("action", flat=True)
        )

        self.assertCountEqual(
            actions,
            [
                ProjectActivity.Action.TASK_CREATED,
                ProjectActivity.Action.TASK_ASSIGNED,
            ],
        )

    def test_edit_task_records_changes(self):
        task = self.make_task()

        self.edit_task(
            task,
            title="Updated Activity Task",
            priority=ProjectTask.Priority.HIGH,
        )

        activity = ProjectActivity.objects.get(
            task=task,
            action=ProjectActivity.Action.TASK_UPDATED,
        )

        self.assertIn(
            "title",
            activity.details["changed_fields"],
        )
        self.assertIn(
            "priority",
            activity.details["changed_fields"],
        )

    def test_reassignment_records_activity(self):
        task = self.make_task()

        self.edit_task(
            task,
            assigned_to=self.member,
        )

        activity = ProjectActivity.objects.get(
            task=task,
            action=ProjectActivity.Action.TASK_ASSIGNED,
        )

        self.assertIsNone(
            activity.details["old_assignee_id"]
        )
        self.assertEqual(
            activity.details["new_assignee_id"],
            self.member.pk,
        )

    def test_unchanged_edit_does_not_log(self):
        task = self.make_task()

        before = ProjectActivity.objects.count()

        self.edit_task(task)

        self.assertEqual(
            ProjectActivity.objects.count(),
            before,
        )

    def test_status_change_records_activity(self):
        task = self.make_task(assigned_to=self.member)

        update_task_status(
            task=task,
            user=self.member,
            status=ProjectTask.Status.IN_PROGRESS,
        )

        activity = ProjectActivity.objects.get(
            task=task,
            action=ProjectActivity.Action.TASK_STATUS_CHANGED,
        )

        self.assertEqual(activity.actor, self.member)
        self.assertEqual(
            activity.details["old_status"],
            ProjectTask.Status.TODO,
        )
        self.assertEqual(
            activity.details["new_status"],
            ProjectTask.Status.IN_PROGRESS,
        )

    def test_completion_records_activity(self):
        task = self.make_task()

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.DONE,
        )

        task.refresh_from_db()

        self.assertIsNotNone(task.completed_at)

        self.assertTrue(
            ProjectActivity.objects.filter(
                task=task,
                action=ProjectActivity.Action.TASK_COMPLETED,
            ).exists()
        )

    def test_reopening_records_activity(self):
        task = self.make_task()

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.DONE,
        )

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.TODO,
        )

        task.refresh_from_db()

        self.assertIsNone(task.completed_at)

        self.assertTrue(
            ProjectActivity.objects.filter(
                task=task,
                action=ProjectActivity.Action.TASK_REOPENED,
            ).exists()
        )

    def test_same_status_does_not_log_again(self):
        task = self.make_task()

        before = ProjectActivity.objects.count()

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.TODO,
        )

        self.assertEqual(
            ProjectActivity.objects.count(),
            before,
        )

    def test_deletion_preserves_activity_history(self):
        task = self.make_task()
        original_id = task.pk
        original_title = task.title

        delete_task(
            task=task,
            user=self.owner,
        )

        self.assertFalse(
            ProjectTask.objects.filter(
                pk=original_id,
            ).exists()
        )

        history = ProjectActivity.objects.filter(
            task_id_snapshot=original_id,
        )

        self.assertEqual(history.count(), 2)

        self.assertTrue(
            history.filter(
                action=ProjectActivity.Action.TASK_DELETED,
            ).exists()
        )

        for activity in history:
            self.assertIsNone(activity.task_id)
            self.assertEqual(
                activity.task_title,
                original_title,
            )

    def test_outsider_cannot_view_activity(self):
        self.make_task()

        with self.assertRaises(PermissionDenied):
            list(
                get_project_activities(
                    project=self.project,
                    user=self.outsider,
                )
            )

    def test_member_can_view_project_activity(self):
        task = self.make_task()

        activities = get_project_activities(
            project=self.project,
            user=self.member,
        )

        self.assertTrue(
            activities.filter(
                task_id_snapshot=task.pk,
            ).exists()
        )

    def test_unauthorized_status_update_creates_no_activity(self):
        task = self.make_task()

        before = ProjectActivity.objects.count()

        with self.assertRaises(PermissionDenied):
            update_task_status(
                task=task,
                user=self.outsider,
                status=ProjectTask.Status.DONE,
            )

        self.assertEqual(
            ProjectActivity.objects.count(),
            before,
        )

    def test_completed_project_rejects_new_activity(self):
        task = self.make_task()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        before = ProjectActivity.objects.count()

        with self.assertRaises(PermissionDenied):
            update_task_status(
                task=task,
                user=self.owner,
                status=ProjectTask.Status.DONE,
            )

        self.assertEqual(
            ProjectActivity.objects.count(),
            before,
        )

    def test_activity_failure_rolls_back_task_creation(self):
        before = ProjectTask.objects.count()

        with patch(
            "workspace.services._record_activity",
            side_effect=RuntimeError("Activity write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.make_task()

        self.assertEqual(
            ProjectTask.objects.count(),
            before,
        )

    def test_activity_failure_rolls_back_status_change(self):
        task = self.make_task()

        with patch(
            "workspace.services._record_activity",
            side_effect=RuntimeError("Activity write failed"),
        ):
            with self.assertRaises(RuntimeError):
                update_task_status(
                    task=task,
                    user=self.owner,
                    status=ProjectTask.Status.DONE,
                )

        task.refresh_from_db()

        self.assertEqual(
            task.status,
            ProjectTask.Status.TODO,
        )
        self.assertIsNone(task.completed_at)

    def test_activity_failure_rolls_back_deletion(self):
        task = self.make_task()

        with patch(
            "workspace.services._record_activity",
            side_effect=RuntimeError("Activity write failed"),
        ):
            with self.assertRaises(RuntimeError):
                delete_task(
                    task=task,
                    user=self.owner,
                )

        self.assertTrue(
            ProjectTask.objects.filter(
                pk=task.pk,
            ).exists()
        )

    def test_other_project_activity_is_excluded(self):
        task = self.make_task()

        other_project = Project.objects.create(
            owner=self.owner,
            title="Separate Activity Project",
            slug="separate-activity-project",
            summary="Separate workspace.",
            description="Project isolation test.",
            status=Project.Status.IN_PROGRESS,
        )

        create_task(
            project=other_project,
            user=self.owner,
            title="Other Project Task",
        )

        activities = get_project_activities(
            project=self.project,
            user=self.owner,
        )

        self.assertEqual(activities.count(), 1)
        self.assertEqual(
            activities.first().task_id_snapshot,
            task.pk,
        )
