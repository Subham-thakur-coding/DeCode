"""Regression tests for project GitHub repository notifications."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.test import TestCase

from notifications.models import Notification
from projects.models import Project, ProjectMembership
from projects.services import create_project, update_project


class GitHubRepositoryNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user(
            email="github-owner@example.com", password="TestPassword123!"
        )
        cls.member = User.objects.create_user(
            email="github-member@example.com", password="TestPassword123!"
        )
        cls.other = User.objects.create_user(
            email="github-outsider@example.com", password="TestPassword123!"
        )
        cls.project = create_project(
            owner=cls.owner,
            title="Repository Notification Test",
            summary="A test project",
            description="Tests repository notifications",
            is_public=True,
        )
        Project.objects.filter(pk=cls.project.pk).update(
            status=Project.Status.IN_PROGRESS
        )
        ProjectMembership.objects.create(
            project=cls.project,
            user=cls.member,
            membership_role=ProjectMembership.MembershipRole.MEMBER,
        )

    def _update(self, **changes):
        return update_project(project=self.project, user=self.owner, **changes)

    def _notifications(self):
        return Notification.objects.filter(
            recipient=self.member,
            notification_type=Notification.Type.GITHUB_ACTIVITY,
        )

    def test_link_creates_notification_after_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._update(repository_url="https://github.com/example/repository")
        self.assertEqual(self._notifications().count(), 0)
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        self.assertEqual(self._notifications().count(), 1)
        notification = self._notifications().get()
        self.assertEqual(notification.actor_id, self.owner.pk)
        self.assertEqual(notification.title, "GitHub repository linked")
        self.assertTrue(notification.target_url.startswith("/"))
        self.assertNotIn("github.com", notification.message)
        self.assertFalse(Notification.objects.filter(
            recipient=self.owner,
            notification_type=Notification.Type.GITHUB_ACTIVITY,
        ).exists())

    def test_duplicate_callback_does_not_duplicate_notification(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._update(repository_url="https://github.com/example/repository")
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        self.assertEqual(self._notifications().count(), 1)

    def test_unchanged_url_does_not_notify(self):
        with self.captureOnCommitCallbacks(execute=True):
            self._update(repository_url="https://github.com/example/repository")
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._update(repository_url="https://github.com/example/repository")
        self.assertEqual(callbacks, [])
        self.assertEqual(self._notifications().count(), 1)

    def test_unrelated_edit_does_not_notify(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._update(summary="An updated summary")
        self.assertEqual(callbacks, [])
        self.assertFalse(self._notifications().exists())

    def test_change_and_unlink_generate_distinct_notifications(self):
        with self.captureOnCommitCallbacks(execute=True):
            self._update(repository_url="https://github.com/example/one")
            self._update(repository_url="https://github.com/example/two")
            self._update(repository_url="")
        self.assertCountEqual(
            list(self._notifications().values_list("title", flat=True)),
            [
                "GitHub repository linked",
                "GitHub repository updated",
                "GitHub repository unlinked",
            ],
        )
        self.assertEqual(self._notifications().count(), 3)

    def test_relink_is_new_event(self):
        with self.captureOnCommitCallbacks(execute=True):
            self._update(repository_url="https://github.com/example/one")
            self._update(repository_url="")
            self._update(repository_url="https://github.com/example/one")
        self.assertEqual(self._notifications().count(), 3)

    def test_non_owner_cannot_change_repository(self):
        with self.assertRaises(PermissionDenied):
            update_project(
                project=self.project,
                user=self.member,
                repository_url="https://github.com/example/one",
            )
        self.assertFalse(self._notifications().exists())

    def test_invalid_repository_does_not_notify(self):
        with self.assertRaises(ValidationError):
            self._update(repository_url="https://not-github.example.com/owner/repo")
        self.assertFalse(self._notifications().exists())

    def test_rollback_does_not_notify(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            try:
                with transaction.atomic():
                    self._update(repository_url="https://github.com/example/one")
                    raise RuntimeError("roll back")
            except RuntimeError:
                pass
        self.assertEqual(callbacks, [])
        self.assertFalse(self._notifications().exists())

    def test_removed_member_does_not_receive_notification(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._update(repository_url="https://github.com/example/one")
        ProjectMembership.objects.filter(
            project=self.project, user=self.member
        ).delete()
        callbacks[0]()
        self.assertFalse(self._notifications().exists())

    def test_inactive_member_does_not_receive_notification(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._update(repository_url="https://github.com/example/one")
        type(self.member).objects.filter(pk=self.member.pk).update(is_active=False)
        callbacks[0]()
        self.assertFalse(self._notifications().exists())

    def test_draft_project_does_not_notify(self):
        Project.objects.filter(pk=self.project.pk).update(status=Project.Status.DRAFT)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._update(repository_url="https://github.com/example/one")
        self.assertEqual(callbacks, [])
        self.assertFalse(self._notifications().exists())

    def test_private_project_does_not_notify(self):
        Project.objects.filter(pk=self.project.pk).update(is_public=False)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._update(repository_url="https://github.com/example/one")
        self.assertEqual(callbacks, [])
        self.assertFalse(self._notifications().exists())

    def test_outsider_does_not_receive_notification(self):
        with self.captureOnCommitCallbacks(execute=True):
            self._update(repository_url="https://github.com/example/one")
        self.assertFalse(Notification.objects.filter(
            recipient=self.other,
            notification_type=Notification.Type.GITHUB_ACTIVITY,
        ).exists())
