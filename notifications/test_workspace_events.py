from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from notifications.models import Notification
from projects.models import Project, ProjectMembership
from workspace.models import ProjectActivity, ProjectTask
from workspace.services import create_task, update_task, update_task_status


User = get_user_model()


class WorkspaceNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-notify-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="workspace-notify-member@example.com",
            password="TestPassword123!",
        )
        cls.other_member = User.objects.create_user(
            email="workspace-notify-other@example.com",
            password="TestPassword123!",
        )
        cls.outsider = User.objects.create_user(
            email="workspace-notify-outsider@example.com",
            password="TestPassword123!",
        )
        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Workspace Notification Project",
            slug="workspace-notification-project",
            summary="Testing workspace notifications.",
            description="Workspace notification event tests.",
            status=Project.Status.IN_PROGRESS,
        )
        for user in (cls.member, cls.other_member):
            ProjectMembership.objects.create(
                project=cls.project,
                user=user,
                membership_role=ProjectMembership.MembershipRole.MEMBER,
            )

    def make_task(self, assigned_to=None):
        return create_task(
            project=self.project,
            user=self.owner,
            title="Implement notifications",
            description="Build the workspace notification tests.",
            assigned_to=assigned_to,
        )

    def edit_task(self, task, **changes):
        values = {
            "title": task.title,
            "description": task.description,
            "priority": task.priority,
            "assigned_to": task.assigned_to,
            "due_date": task.due_date,
        }
        values.update(changes)
        return update_task(task=task, user=self.owner, **values)

    def notifications(self):
        return Notification.objects.filter(
            notification_type=Notification.Type.WORKSPACE_ACTIVITY
        )

    def test_initial_assignment_notifies_assignee_only(self):
        with self.captureOnCommitCallbacks(execute=True):
            task = self.make_task(assigned_to=self.member)

        notification = self.notifications().get()
        self.assertEqual(notification.recipient_id, self.member.pk)
        self.assertEqual(notification.actor_id, self.owner.pk)
        self.assertEqual(notification.title, "Task assigned to you")
        self.assertEqual(
            notification.target_url,
            reverse("workspace:dashboard", kwargs={"slug": self.project.slug}),
        )
        activity = ProjectActivity.objects.get(
            task=task, action=ProjectActivity.Action.TASK_ASSIGNED
        )
        self.assertEqual(
            notification.event_key,
            f"workspace:activity:{activity.pk}:recipient:{self.member.pk}",
        )

    def test_unassigned_task_has_no_notification(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.make_task()
        self.assertFalse(self.notifications().exists())

    def test_reassignment_notifies_only_new_assignee(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            self.edit_task(task, assigned_to=self.other_member)
        notification = self.notifications().get()
        self.assertEqual(notification.recipient_id, self.other_member.pk)

    def test_unchanged_assignment_does_not_notify(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            self.edit_task(task)
        self.assertFalse(self.notifications().exists())

    def test_details_only_edit_does_not_notify(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            self.edit_task(task, title="Updated notification task")
        self.assertFalse(self.notifications().exists())

    def test_unassignment_does_not_notify(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            self.edit_task(task, assigned_to=None)
        self.assertFalse(self.notifications().exists())

    def test_member_completion_notifies_owner(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(task=task, user=self.member, status=ProjectTask.Status.DONE)
        notification = self.notifications().get()
        self.assertEqual(notification.recipient_id, self.owner.pk)
        self.assertEqual(notification.actor_id, self.member.pk)
        self.assertEqual(notification.title, "Workspace task completed")

    def test_owner_completion_does_not_notify_self(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(task=task, user=self.owner, status=ProjectTask.Status.DONE)
        self.assertFalse(self.notifications().exists())

    def test_owner_reopening_notifies_assignee(self):
        task = self.make_task(assigned_to=self.member)
        update_task_status(task=task, user=self.owner, status=ProjectTask.Status.DONE)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(task=task, user=self.owner, status=ProjectTask.Status.TODO)
        notification = self.notifications().get()
        self.assertEqual(notification.recipient_id, self.member.pk)
        self.assertEqual(notification.title, "Workspace task reopened")

    def test_member_reopening_does_not_notify_self(self):
        task = self.make_task(assigned_to=self.member)
        update_task_status(task=task, user=self.owner, status=ProjectTask.Status.DONE)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(task=task, user=self.member, status=ProjectTask.Status.TODO)
        self.assertFalse(self.notifications().exists())

    def test_routine_status_change_does_not_notify(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(
                task=task, user=self.member, status=ProjectTask.Status.IN_PROGRESS
            )
        self.assertFalse(self.notifications().exists())

    def test_repeating_same_status_does_not_duplicate_notification(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            update_task_status(task=task, user=self.member, status=ProjectTask.Status.DONE)
            update_task_status(task=task, user=self.member, status=ProjectTask.Status.DONE)
        self.assertEqual(self.notifications().count(), 1)

    def test_unauthorized_assignment_creates_no_notification(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(ValidationError):
                self.make_task(assigned_to=self.outsider)
        self.assertFalse(self.notifications().exists())

    def test_unauthorized_status_update_creates_no_notification(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(PermissionDenied):
                update_task_status(
                    task=task, user=self.outsider, status=ProjectTask.Status.DONE
                )
        self.assertFalse(self.notifications().exists())

    def test_rolled_back_assignment_creates_no_notification(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.make_task(assigned_to=self.member)
                    raise RuntimeError("Rollback the assignment")
        self.assertEqual(callbacks, [])
        self.assertFalse(self.notifications().exists())

    def test_rolled_back_completion_creates_no_notification(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    update_task_status(
                        task=task, user=self.member, status=ProjectTask.Status.DONE
                    )
                    raise RuntimeError("Rollback completion")
        self.assertEqual(callbacks, [])
        self.assertFalse(self.notifications().exists())

    def test_inactive_recipient_is_not_notified(self):
        task = self.make_task(assigned_to=self.member)
        with self.captureOnCommitCallbacks(execute=True):
            self.edit_task(task, assigned_to=self.other_member)
            User.objects.filter(pk=self.other_member.pk).update(is_active=False)
        self.assertFalse(self.notifications().exists())

    def test_removed_member_is_not_notified(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.make_task(assigned_to=self.member)
            ProjectMembership.objects.filter(
                project=self.project, user=self.member
            ).delete()
        self.assertFalse(self.notifications().exists())
