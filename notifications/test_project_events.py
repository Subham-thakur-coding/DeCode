
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from notifications.models import Notification

from projects.models import (
    Project,
    ProjectApplication,
    ProjectMembership,
)
from projects.services import (
    accept_application,
    apply_to_project,
    create_project,
    create_project_role,
    publish_project,
    reject_application,
)


User = get_user_model()


class ProjectNotificationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="notification-project-owner@example.com",
            password="TestPassword123!",
        )

        cls.applicant = User.objects.create_user(
            email="notification-project-applicant@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="notification-project-outsider@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="DeCode Notification Project",
            summary="Testing automatic project notifications.",
            description="A collaborative Django project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Backend Developer",
            description="Build backend features.",
            positions=2,
        )

        publish_project(
            project=self.project,
            user=self.owner,
        )

        self.project.refresh_from_db()

    def _apply(self):
        with self.captureOnCommitCallbacks(execute=True):
            return apply_to_project(
                project=self.project,
                applicant=self.applicant,
                role=self.role,
                message="I would like to contribute.",
            )

    def _accept(self, application, reviewer=None):
        with self.captureOnCommitCallbacks(execute=True):
            return accept_application(
                application=application,
                reviewer=reviewer or self.owner,
            )

    def _reject(self, application, reviewer=None):
        with self.captureOnCommitCallbacks(execute=True):
            return reject_application(
                application=application,
                reviewer=reviewer or self.owner,
            )

    def test_application_notifies_project_owner(self):
        application = self._apply()

        notification = Notification.objects.get(
            recipient=self.owner,
            notification_type=Notification.Type.PROJECT_APPLICATION,
        )

        self.assertEqual(notification.actor, self.applicant)
        self.assertFalse(notification.is_read)
        self.assertEqual(
            notification.target_url,
            reverse(
                "projects:applications",
                kwargs={"slug": self.project.slug},
            ),
        )
        self.assertIn(
            self.project.title,
            notification.message,
        )
        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )

    def test_application_does_not_notify_applicant(self):
        self._apply()

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.applicant,
            ).exists()
        )

    def test_acceptance_notifies_applicant(self):
        application = self._apply()
        membership = self._accept(application)

        notification = Notification.objects.get(
            recipient=self.applicant,
            notification_type=Notification.Type.APPLICATION_ACCEPTED,
        )

        self.assertEqual(notification.actor, self.owner)
        self.assertEqual(
            notification.target_url,
            reverse(
                "projects:detail",
                kwargs={"slug": self.project.slug},
            ),
        )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.ACCEPTED,
        )
        self.assertEqual(membership.user, self.applicant)

        self.assertTrue(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.applicant,
            ).exists()
        )

    def test_rejection_notifies_applicant(self):
        application = self._apply()
        self._reject(application)

        notification = Notification.objects.get(
            recipient=self.applicant,
            notification_type=Notification.Type.APPLICATION_REJECTED,
        )

        self.assertEqual(notification.actor, self.owner)
        self.assertEqual(
            notification.target_url,
            reverse(
                "projects:detail",
                kwargs={"slug": self.project.slug},
            ),
        )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.REJECTED,
        )

    def test_acceptance_does_not_notify_project_owner(self):
        application = self._apply()
        self._accept(application)

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
            ).count(),
            1,
        )

    def test_rejection_does_not_notify_project_owner(self):
        application = self._apply()
        self._reject(application)

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
            ).count(),
            1,
        )

    def test_duplicate_pending_application_creates_no_notification(self):
        self._apply()

        with self.assertRaises(ValidationError):
            self._apply()

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
                notification_type=Notification.Type.PROJECT_APPLICATION,
            ).count(),
            1,
        )

    def test_application_cannot_be_accepted_twice(self):
        application = self._apply()
        self._accept(application)

        with self.assertRaises(ValidationError):
            self._accept(application)

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.applicant,
                notification_type=Notification.Type.APPLICATION_ACCEPTED,
            ).count(),
            1,
        )

    def test_application_cannot_be_rejected_twice(self):
        application = self._apply()
        self._reject(application)

        with self.assertRaises(ValidationError):
            self._reject(application)

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.applicant,
                notification_type=Notification.Type.APPLICATION_REJECTED,
            ).count(),
            1,
        )

    def test_unauthorized_acceptance_creates_no_notification(self):
        application = self._apply()

        with self.assertRaises(PermissionDenied):
            self._accept(
                application,
                reviewer=self.outsider,
            )

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.applicant,
                notification_type=Notification.Type.APPLICATION_ACCEPTED,
            ).exists()
        )

    def test_unauthorized_rejection_creates_no_notification(self):
        application = self._apply()

        with self.assertRaises(PermissionDenied):
            self._reject(
                application,
                reviewer=self.outsider,
            )

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.applicant,
                notification_type=Notification.Type.APPLICATION_REJECTED,
            ).exists()
        )

    def test_application_rollback_creates_no_notification(self):
        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    apply_to_project(
                        project=self.project,
                        applicant=self.applicant,
                        role=self.role,
                        message="Rollback test.",
                    )
                    raise RuntimeError("Rollback application")

        self.assertFalse(
            ProjectApplication.objects.filter(
                project=self.project,
                applicant=self.applicant,
            ).exists()
        )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_acceptance_rollback_creates_no_notification(self):
        application = self._apply()

        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    accept_application(
                        application=application,
                        reviewer=self.owner,
                    )
                    raise RuntimeError("Rollback acceptance")

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )

        self.assertFalse(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.applicant,
            ).exists()
        )

        self.assertFalse(
            Notification.objects.filter(
                notification_type=Notification.Type.APPLICATION_ACCEPTED,
            ).exists()
        )

    def test_rejection_rollback_creates_no_notification(self):
        application = self._apply()

        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    reject_application(
                        application=application,
                        reviewer=self.owner,
                    )
                    raise RuntimeError("Rollback rejection")

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )

        self.assertFalse(
            Notification.objects.filter(
                notification_type=Notification.Type.APPLICATION_REJECTED,
            ).exists()
        )
