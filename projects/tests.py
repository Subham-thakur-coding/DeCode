
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from .models import (
    Project,
    ProjectApplication,
    ProjectMembership,
)
from .services import (
    accept_application,
    apply_to_project,
    create_project,
    create_project_role,
    get_developer_projects,
    publish_project,
    reject_application,
    start_project,
    complete_project,
    withdraw_application,
)


User = get_user_model()


class ProjectRecruitmentTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="recruit-owner@example.com",
            password="TestPassword123!",
        )

        cls.applicant = User.objects.create_user(
            email="recruit-applicant@example.com",
            password="TestPassword123!",
        )

        cls.second_applicant = User.objects.create_user(
            email="recruit-second@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="recruit-outsider@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="DeCode Recruitment Test",
            summary="Testing the project recruitment workflow.",
            description="A collaborative Django development project.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Backend Developer",
            description="Develop Django backend features.",
            positions=1,
        )

        publish_project(
            project=self.project,
            user=self.owner,
        )

        self.project.refresh_from_db()

    def apply(self, user=None):
        return apply_to_project(
            project=self.project,
            applicant=user or self.applicant,
            role=self.role,
            message="I would like to contribute.",
        )

    def test_project_is_published_for_recruitment(self):
        self.assertEqual(
            self.project.status,
            Project.Status.RECRUITING,
        )

    def test_owner_membership_is_created(self):
        self.assertTrue(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.owner,
                membership_role=ProjectMembership.MembershipRole.OWNER,
            ).exists()
        )

    def test_developer_can_apply(self):
        application = self.apply()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )
        self.assertEqual(application.applicant, self.applicant)
        self.assertEqual(application.role, self.role)

    def test_owner_cannot_apply_to_own_project(self):
        with self.assertRaises(ValidationError):
            self.apply(self.owner)

    def test_duplicate_pending_application_is_blocked(self):
        self.apply()

        with self.assertRaises(ValidationError):
            self.apply()

    def test_owner_can_accept_application(self):
        application = self.apply()

        membership = accept_application(
            application=application,
            reviewer=self.owner,
        )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.ACCEPTED,
        )
        self.assertEqual(application.reviewed_by, self.owner)
        self.assertIsNotNone(application.reviewed_at)

        self.assertEqual(membership.user, self.applicant)
        self.assertEqual(membership.project, self.project)
        self.assertEqual(membership.project_role, self.role)
        self.assertEqual(
            membership.membership_role,
            ProjectMembership.MembershipRole.MEMBER,
        )

    def test_outsider_cannot_accept_application(self):
        application = self.apply()

        with self.assertRaises(PermissionDenied):
            accept_application(
                application=application,
                reviewer=self.outsider,
            )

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

    def test_application_cannot_be_accepted_twice(self):
        application = self.apply()

        accept_application(
            application=application,
            reviewer=self.owner,
        )

        with self.assertRaises(ValidationError):
            accept_application(
                application=application,
                reviewer=self.owner,
            )

        self.assertEqual(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.applicant,
            ).count(),
            1,
        )

    def test_role_capacity_is_enforced(self):
        first = self.apply(self.applicant)
        second = self.apply(self.second_applicant)

        accept_application(
            application=first,
            reviewer=self.owner,
        )

        with self.assertRaises(ValidationError):
            accept_application(
                application=second,
                reviewer=self.owner,
            )

        second.refresh_from_db()

        self.assertEqual(
            second.status,
            ProjectApplication.Status.PENDING,
        )

        self.assertFalse(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.second_applicant,
            ).exists()
        )

    def test_filled_role_rejects_new_applications(self):
        first = self.apply(self.applicant)

        accept_application(
            application=first,
            reviewer=self.owner,
        )

        with self.assertRaises(ValidationError):
            self.apply(self.second_applicant)

    def test_owner_can_reject_application(self):
        application = self.apply()

        reject_application(
            application=application,
            reviewer=self.owner,
        )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.REJECTED,
        )

        self.assertFalse(
            ProjectMembership.objects.filter(
                project=self.project,
                user=self.applicant,
            ).exists()
        )

    def test_applicant_can_withdraw_pending_application(self):
        application = self.apply()

        withdraw_application(
            application=application,
            applicant=self.applicant,
        )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.WITHDRAWN,
        )

    def test_other_user_cannot_withdraw_application(self):
        application = self.apply()

        with self.assertRaises(PermissionDenied):
            withdraw_application(
                application=application,
                applicant=self.outsider,
            )

    def test_accepted_member_cannot_apply_again(self):
        application = self.apply()

        accept_application(
            application=application,
            reviewer=self.owner,
        )

        with self.assertRaises(ValidationError):
            self.apply()

    def test_project_moves_from_ongoing_to_completed(self):
        application = self.apply()

        accept_application(
            application=application,
            reviewer=self.owner,
        )

        start_project(
            project=self.project,
            user=self.owner,
        )

        ongoing = get_developer_projects(self.applicant)

        self.assertIn(
            self.project,
            list(ongoing["ongoing"]),
        )

        complete_project(
            project=self.project,
            user=self.owner,
        )

        completed = get_developer_projects(self.applicant)

        self.assertNotIn(
            self.project,
            list(completed["ongoing"]),
        )
        self.assertIn(
            self.project,
            list(completed["completed"]),
        )
