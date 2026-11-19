
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from moderation.models import AccountRestriction

from .models import (
    Project,
    ProjectApplication,
    ProjectMembership,
    ProjectRole,
)
from .services import (
    accept_application,
    apply_to_project,
    cancel_project,
    complete_project,
    create_project,
    create_project_role,
    get_developer_projects,
    publish_project,
    reject_application,
    start_project,
    update_project,
    update_project_role,
    withdraw_application,
)


User = get_user_model()


class ProjectAccountRestrictionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="projects-restricted-owner@example.com",
            password="TestPassword123!",
        )

        cls.applicant = User.objects.create_user(
            email="projects-restricted-applicant@example.com",
            password="TestPassword123!",
        )

        cls.moderator = User.objects.create_user(
            email="projects-restriction-moderator@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="projects-unrestricted-user@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.project = create_project(
            owner=self.owner,
            title="Restriction Test Project",
            summary="Project restriction security testing.",
            description="Testing protected project operations.",
        )

        self.role = create_project_role(
            project=self.project,
            user=self.owner,
            title="Backend Developer",
            description="Develop backend features.",
            positions=3,
        )

    def restrict(
        self,
        user=None,
        restriction_type=AccountRestriction.RestrictionType.PROJECTS,
        *,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user or self.owner,
            restriction_type=restriction_type,
            reason="Projects restriction security test",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.moderator if revoked else None,
        )

    def publish(self):
        return publish_project(
            project=self.project,
            user=self.owner,
        )

    def apply(self):
        return apply_to_project(
            project=self.project,
            applicant=self.applicant,
            role=self.role,
            message="I would like to contribute.",
        )

    def test_projects_restriction_blocks_project_creation(self):
        self.restrict()

        before = Project.objects.count()

        with self.assertRaises(ValidationError):
            create_project(
                owner=self.owner,
                title="Blocked Project",
                summary="Blocked project creation.",
                description="Should not be saved.",
            )

        self.assertEqual(Project.objects.count(), before)

    def test_platform_restriction_blocks_project_creation(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        before = Project.objects.count()

        with self.assertRaises(ValidationError):
            create_project(
                owner=self.owner,
                title="Platform Blocked Project",
                summary="Blocked by platform restriction.",
                description="Should not be saved.",
            )

        self.assertEqual(Project.objects.count(), before)

    def test_projects_restriction_blocks_project_update(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            update_project(
                project=self.project,
                user=self.owner,
                title="Unauthorized Title",
            )

        self.project.refresh_from_db()
        self.assertEqual(
            self.project.title,
            "Restriction Test Project",
        )

    def test_projects_restriction_blocks_role_creation(self):
        self.restrict()

        before = ProjectRole.objects.count()

        with self.assertRaises(ValidationError):
            create_project_role(
                project=self.project,
                user=self.owner,
                title="Blocked Role",
                positions=2,
            )

        self.assertEqual(ProjectRole.objects.count(), before)

    def test_projects_restriction_blocks_role_update(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            update_project_role(
                role=self.role,
                user=self.owner,
                title="Unauthorized Role",
            )

        self.role.refresh_from_db()
        self.assertEqual(
            self.role.title,
            "Backend Developer",
        )

    def test_projects_restriction_blocks_publishing(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            self.publish()

        self.project.refresh_from_db()
        self.assertEqual(
            self.project.status,
            Project.Status.DRAFT,
        )

    def test_projects_restriction_blocks_application_submission(self):
        self.publish()

        self.restrict(user=self.applicant)

        before = ProjectApplication.objects.count()

        with self.assertRaises(ValidationError):
            self.apply()

        self.assertEqual(
            ProjectApplication.objects.count(),
            before,
        )

    def test_platform_restriction_blocks_application_submission(self):
        self.publish()

        self.restrict(
            user=self.applicant,
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        before = ProjectApplication.objects.count()

        with self.assertRaises(ValidationError):
            self.apply()

        self.assertEqual(
            ProjectApplication.objects.count(),
            before,
        )

    def test_projects_restriction_blocks_application_acceptance(self):
        self.publish()
        application = self.apply()

        self.restrict()

        before = ProjectMembership.objects.count()

        with self.assertRaises(ValidationError):
            accept_application(
                application=application,
                reviewer=self.owner,
            )

        application.refresh_from_db()

        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )
        self.assertEqual(
            ProjectMembership.objects.count(),
            before,
        )

    def test_projects_restriction_blocks_application_rejection(self):
        self.publish()
        application = self.apply()

        self.restrict()

        with self.assertRaises(ValidationError):
            reject_application(
                application=application,
                reviewer=self.owner,
            )

        application.refresh_from_db()
        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )

    def test_projects_restriction_blocks_application_withdrawal(self):
        self.publish()
        application = self.apply()

        self.restrict(user=self.applicant)

        with self.assertRaises(ValidationError):
            withdraw_application(
                application=application,
                applicant=self.applicant,
            )

        application.refresh_from_db()
        self.assertEqual(
            application.status,
            ProjectApplication.Status.PENDING,
        )

    def test_projects_restriction_blocks_project_start(self):
        self.publish()
        self.restrict()

        with self.assertRaises(ValidationError):
            start_project(
                project=self.project,
                user=self.owner,
            )

        self.project.refresh_from_db()
        self.assertEqual(
            self.project.status,
            Project.Status.RECRUITING,
        )

    def test_projects_restriction_blocks_project_completion(self):
        self.publish()

        start_project(
            project=self.project,
            user=self.owner,
        )

        self.restrict()

        with self.assertRaises(ValidationError):
            complete_project(
                project=self.project,
                user=self.owner,
            )

        self.project.refresh_from_db()
        self.assertEqual(
            self.project.status,
            Project.Status.IN_PROGRESS,
        )

    def test_projects_restriction_blocks_project_cancellation(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            cancel_project(
                project=self.project,
                user=self.owner,
            )

        self.project.refresh_from_db()
        self.assertEqual(
            self.project.status,
            Project.Status.DRAFT,
        )

    def test_expired_restriction_allows_project_creation(self):
        self.restrict(
            expires_at=timezone.now() - timedelta(days=1),
        )

        before = Project.objects.count()

        create_project(
            owner=self.owner,
            title="Allowed After Expiration",
            summary="Expired restriction test.",
            description="Creation should succeed.",
        )

        self.assertEqual(
            Project.objects.count(),
            before + 1,
        )

    def test_revoked_restriction_allows_project_creation(self):
        self.restrict(revoked=True)

        before = Project.objects.count()

        create_project(
            owner=self.owner,
            title="Allowed After Revocation",
            summary="Revoked restriction test.",
            description="Creation should succeed.",
        )

        self.assertEqual(
            Project.objects.count(),
            before + 1,
        )

    def test_chat_restriction_does_not_block_projects(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.CHAT,
        )

        project = create_project(
            owner=self.owner,
            title="Allowed With Chat Restriction",
            summary="Unrelated restriction test.",
            description="Project creation should succeed.",
        )

        self.assertIsNotNone(project.pk)

    def test_community_restriction_does_not_block_projects(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
        )

        project = create_project(
            owner=self.owner,
            title="Allowed With Community Restriction",
            summary="Unrelated restriction test.",
            description="Project creation should succeed.",
        )

        self.assertIsNotNone(project.pk)

    def test_restriction_does_not_affect_other_users(self):
        self.restrict()

        project = create_project(
            owner=self.other_user,
            title="Unrestricted Developer Project",
            summary="Other user remains unrestricted.",
            description="Project creation should succeed.",
        )

        self.assertEqual(
            project.owner,
            self.other_user,
        )

    def test_restricted_user_can_read_project_portfolio(self):
        self.restrict()

        result = get_developer_projects(self.owner)

        self.assertIn("ongoing", result)
        self.assertIn("completed", result)

    def test_restriction_preserves_existing_project_data(self):
        self.restrict()

        self.assertTrue(
            Project.objects.filter(
                pk=self.project.pk,
            ).exists()
        )

        self.assertTrue(
            ProjectRole.objects.filter(
                pk=self.role.pk,
            ).exists()
        )
