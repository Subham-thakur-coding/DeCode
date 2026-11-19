
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.test import TestCase

from moderation.models import ModerationReport
from moderation.permissions import (
    AUDIT_PERMISSION,
    MANAGE_PERMISSION,
    MODERATOR_GROUP_NAME,
    REVIEW_PERMISSION,
    can_manage_moderation,
    can_manage_moderator_roles,
    can_review_report,
    can_review_reports,
    can_view_moderation_audit,
    has_moderation_permission,
    is_active_authenticated_user,
    is_superuser,
    require_manage_moderation,
    require_manage_moderator_roles,
    require_review_report,
    require_review_reports,
    require_view_moderation_audit,
)


User = get_user_model()


class ModeratorPermissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command("setup_moderators", verbosity=0)

        cls.developer = User.objects.create_user(
            email="developer@example.com",
            password="TestPassword123!",
        )

        cls.staff_user = User.objects.create_user(
            email="staff@example.com",
            password="TestPassword123!",
            is_staff=True,
        )

        cls.moderator = User.objects.create_user(
            email="moderator@example.com",
            password="TestPassword123!",
        )

        cls.superuser = User.objects.create_superuser(
            email="superuser@example.com",
            password="TestPassword123!",
        )

        cls.inactive_moderator = User.objects.create_user(
            email="inactive@example.com",
            password="TestPassword123!",
            is_active=False,
        )

        cls.reporter = User.objects.create_user(
            email="reporter@example.com",
            password="TestPassword123!",
        )

        group = Group.objects.get(
            name=MODERATOR_GROUP_NAME
        )

        cls.moderator.groups.add(group)
        cls.inactive_moderator.groups.add(group)

        cls.report = ModerationReport.objects.create(
            reporter=cls.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=1,
            reason=ModerationReport.Reason.SPAM,
            description="Reported for testing.",
        )

        cls.own_report = ModerationReport.objects.create(
            reporter=cls.moderator,
            target_type=ModerationReport.TargetType.POST,
            target_id=2,
            reason=ModerationReport.Reason.SPAM,
        )

    def test_developer_is_authenticated_and_active(self):
        self.assertTrue(
            is_active_authenticated_user(self.developer)
        )

    def test_inactive_user_is_not_eligible(self):
        self.assertFalse(
            is_active_authenticated_user(
                self.inactive_moderator
            )
        )

    def test_none_is_not_eligible(self):
        self.assertFalse(
            is_active_authenticated_user(None)
        )

    def test_developer_has_no_moderation_permissions(self):
        self.assertFalse(
            can_review_reports(self.developer)
        )
        self.assertFalse(
            can_manage_moderation(self.developer)
        )
        self.assertFalse(
            can_view_moderation_audit(self.developer)
        )

    def test_is_staff_alone_grants_no_moderation_access(self):
        self.assertFalse(
            can_review_reports(self.staff_user)
        )
        self.assertFalse(
            can_manage_moderation(self.staff_user)
        )
        self.assertFalse(
            can_view_moderation_audit(self.staff_user)
        )

    def test_moderator_can_review_reports(self):
        self.assertTrue(
            can_review_reports(self.moderator)
        )

    def test_moderator_can_manage_moderation(self):
        self.assertTrue(
            can_manage_moderation(self.moderator)
        )

    def test_moderator_can_view_audit(self):
        self.assertTrue(
            can_view_moderation_audit(self.moderator)
        )

    def test_moderator_does_not_need_staff_status(self):
        self.assertFalse(self.moderator.is_staff)
        self.assertTrue(
            can_review_reports(self.moderator)
        )

    def test_superuser_has_all_moderation_permissions(self):
        self.assertTrue(
            can_review_reports(self.superuser)
        )
        self.assertTrue(
            can_manage_moderation(self.superuser)
        )
        self.assertTrue(
            can_view_moderation_audit(self.superuser)
        )

    def test_inactive_moderator_is_denied(self):
        self.assertFalse(
            can_review_reports(self.inactive_moderator)
        )
        self.assertFalse(
            can_manage_moderation(self.inactive_moderator)
        )
        self.assertFalse(
            can_view_moderation_audit(
                self.inactive_moderator
            )
        )

    def test_superuser_detection(self):
        self.assertTrue(
            is_superuser(self.superuser)
        )
        self.assertFalse(
            is_superuser(self.moderator)
        )

    def test_only_superuser_can_manage_roles(self):
        self.assertTrue(
            can_manage_moderator_roles(self.superuser)
        )
        self.assertFalse(
            can_manage_moderator_roles(self.moderator)
        )
        self.assertFalse(
            can_manage_moderator_roles(self.staff_user)
        )

    def test_moderator_can_review_other_user_report(self):
        self.assertTrue(
            can_review_report(
                self.moderator,
                self.report,
            )
        )

    def test_moderator_cannot_review_own_report(self):
        self.assertFalse(
            can_review_report(
                self.moderator,
                self.own_report,
            )
        )

    def test_developer_cannot_review_report(self):
        self.assertFalse(
            can_review_report(
                self.developer,
                self.report,
            )
        )

    def test_report_review_requires_report(self):
        self.assertFalse(
            can_review_report(
                self.moderator,
                None,
            )
        )

    def test_review_permission_is_required(self):
        self.assertTrue(
            has_moderation_permission(
                self.moderator,
                REVIEW_PERMISSION,
            )
        )
        self.assertFalse(
            has_moderation_permission(
                self.developer,
                REVIEW_PERMISSION,
            )
        )

    def test_manage_permission_is_required(self):
        self.assertTrue(
            has_moderation_permission(
                self.moderator,
                MANAGE_PERMISSION,
            )
        )

    def test_audit_permission_is_required(self):
        self.assertTrue(
            has_moderation_permission(
                self.moderator,
                AUDIT_PERMISSION,
            )
        )

    def test_require_review_reports_denies_developer(self):
        with self.assertRaises(PermissionDenied):
            require_review_reports(self.developer)

    def test_require_manage_moderation_denies_staff(self):
        with self.assertRaises(PermissionDenied):
            require_manage_moderation(self.staff_user)

    def test_require_audit_denies_developer(self):
        with self.assertRaises(PermissionDenied):
            require_view_moderation_audit(self.developer)

    def test_require_role_management_denies_moderator(self):
        with self.assertRaises(PermissionDenied):
            require_manage_moderator_roles(self.moderator)

    def test_require_role_management_allows_superuser(self):
        require_manage_moderator_roles(self.superuser)

    def test_require_review_report_denies_self_review(self):
        with self.assertRaises(PermissionDenied):
            require_review_report(
                self.moderator,
                self.own_report,
            )

    def test_require_review_report_allows_moderator(self):
        require_review_report(
            self.moderator,
            self.report,
        )


class ModeratorGroupSetupTests(TestCase):

    def test_setup_creates_group(self):
        call_command("setup_moderators", verbosity=0)

        self.assertTrue(
            Group.objects.filter(
                name=MODERATOR_GROUP_NAME
            ).exists()
        )

    def test_setup_assigns_exact_permissions(self):
        call_command("setup_moderators", verbosity=0)

        group = Group.objects.get(
            name=MODERATOR_GROUP_NAME
        )

        actual = set(
            group.permissions.values_list(
                "codename",
                flat=True,
            )
        )

        self.assertEqual(
            actual,
            {
                "review_reports",
                "manage_moderation",
                "view_moderation_audit",
            },
        )

    def test_setup_is_idempotent(self):
        call_command("setup_moderators", verbosity=0)
        call_command("setup_moderators", verbosity=0)

        self.assertEqual(
            Group.objects.filter(
                name=MODERATOR_GROUP_NAME
            ).count(),
            1,
        )

    def test_setup_removes_unapproved_permissions(self):
        call_command("setup_moderators", verbosity=0)

        group = Group.objects.get(
            name=MODERATOR_GROUP_NAME
        )

        extra_permission = Permission.objects.get(
            content_type__app_label="moderation",
            content_type__model="moderationreport",
            codename="delete_moderationreport",
        )

        group.permissions.add(extra_permission)

        call_command("setup_moderators", verbosity=0)

        self.assertFalse(
            group.permissions.filter(
                pk=extra_permission.pk
            ).exists()
        )
