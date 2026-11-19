
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone

from moderation.enforcement_services import restrict_reported_account
from moderation.models import (
    AccountRestriction,
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)


User = get_user_model()


class AccountRestrictionEnforcementTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="restriction-reporter@example.com",
            password="TestPassword123!",
        )
        cls.target = User.objects.create_user(
            email="restriction-target@example.com",
            password="TestPassword123!",
        )
        cls.moderator = User.objects.create_user(
            email="restriction-moderator@example.com",
            password="TestPassword123!",
        )
        cls.other_moderator = User.objects.create_user(
            email="restriction-other-moderator@example.com",
            password="TestPassword123!",
        )
        cls.regular_user = User.objects.create_user(
            email="restriction-regular@example.com",
            password="TestPassword123!",
        )
        cls.superuser = User.objects.create_superuser(
            email="restriction-superuser@example.com",
            password="TestPassword123!",
        )

        for moderator in (cls.moderator, cls.other_moderator):
            for codename in ("review_reports", "manage_moderation"):
                moderator.user_permissions.add(
                    Permission.objects.get(
                        codename=codename,
                        content_type__app_label="moderation",
                    )
                )

    def setUp(self):
        self.report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.target.pk,
            reason=ModerationReport.Reason.SPAM,
            status=ModerationReport.Status.IN_REVIEW,
            reviewed_by=self.moderator,
        )

    def enforce(
        self,
        moderator=None,
        restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
        reason="Repeated community spam",
        expires_at=None,
    ):
        return restrict_reported_account(
            report_id=self.report.pk,
            moderator=moderator or self.moderator,
            restriction_type=restriction_type,
            reason=reason,
            expires_at=expires_at,
        )

    def test_success_creates_restriction_action_and_audit(self):
        restriction = self.enforce()

        self.report.refresh_from_db()

        self.assertEqual(restriction.user_id, self.target.pk)
        self.assertEqual(restriction.issued_by_id, self.moderator.pk)
        self.assertEqual(
            restriction.restriction_type,
            AccountRestriction.RestrictionType.COMMUNITY,
        )
        self.assertEqual(
            restriction.reason,
            "Repeated community spam",
        )
        self.assertTrue(restriction.is_currently_active)
        self.assertIsNone(restriction.expires_at)
        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )

        action = ModerationAction.objects.get(report=self.report)
        self.assertEqual(
            action.action_type,
            ModerationAction.ActionType.RESTRICT_ACCOUNT,
        )

        audit = ModerationAuditLog.objects.get(
            report=self.report,
            event_type="ACCOUNT_RESTRICTED",
        )
        self.assertEqual(
            audit.details["restriction_id"],
            restriction.pk,
        )
        self.assertEqual(
            audit.details["user_id"],
            self.target.pk,
        )

    def test_all_supported_restriction_types(self):
        for restriction_type in AccountRestriction.RestrictionType.values:
            with self.subTest(restriction_type=restriction_type):
                restriction = self.enforce(
                    restriction_type=restriction_type,
                )
                self.assertEqual(
                    restriction.restriction_type,
                    restriction_type,
                )

        self.assertEqual(
            AccountRestriction.objects.filter(user=self.target).count(),
            4,
        )

    def test_duplicate_active_restriction_rejected(self):
        self.enforce()

        with self.assertRaises(ValidationError):
            self.enforce()

        self.assertEqual(
            AccountRestriction.objects.filter(user=self.target).count(),
            1,
        )
        self.assertEqual(self.report.actions.count(), 1)
        self.assertEqual(self.report.audit_events.count(), 1)

    def test_expired_restriction_allows_new_restriction(self):
        previous = AccountRestriction.objects.create(
            user=self.target,
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
            reason="Previous restriction",
            issued_by=self.moderator,
            issued_at=timezone.now() - timedelta(days=5),
            expires_at=timezone.now() - timedelta(days=1),
        )

        self.assertFalse(previous.is_currently_active)

        new_restriction = self.enforce()

        self.assertNotEqual(previous.pk, new_restriction.pk)
        self.assertTrue(new_restriction.is_currently_active)

    def test_revoked_restriction_allows_new_restriction(self):
        AccountRestriction.objects.create(
            user=self.target,
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
            reason="Previous restriction",
            issued_by=self.moderator,
            revoked_at=timezone.now(),
            revoked_by=self.moderator,
        )

        restriction = self.enforce()

        self.assertTrue(restriction.is_currently_active)

    def test_future_expiry_is_accepted(self):
        expiry = timezone.now() + timedelta(days=7)

        restriction = self.enforce(expires_at=expiry)

        self.assertEqual(restriction.expires_at, expiry)

    def test_past_expiry_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(
                expires_at=timezone.now() - timedelta(minutes=1),
            )

    def test_naive_expiry_rejected(self):
        naive_expiry = timezone.now().replace(tzinfo=None)

        with self.assertRaises(ValidationError):
            self.enforce(expires_at=naive_expiry)

    def test_invalid_expiry_type_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(expires_at="tomorrow")

    def test_empty_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(reason="   ")

    def test_oversized_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(reason="A" * 2001)

    def test_invalid_restriction_type_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(restriction_type="INVALID")

    def test_regular_user_denied(self):
        with self.assertRaises(PermissionDenied):
            self.enforce(moderator=self.regular_user)

    def test_unassigned_moderator_denied(self):
        with self.assertRaises(PermissionDenied):
            self.enforce(moderator=self.other_moderator)

    def test_self_review_denied(self):
        self.report.reporter = self.moderator
        self.report.save(update_fields=["reporter"])

        with self.assertRaises(PermissionDenied):
            self.enforce()

    def test_self_restriction_denied(self):
        self.report.target_id = self.moderator.pk
        self.report.save(update_fields=["target_id"])

        with self.assertRaises(PermissionDenied):
            self.enforce()

    def test_superuser_target_denied(self):
        self.report.target_id = self.superuser.pk
        self.report.save(update_fields=["target_id"])

        with self.assertRaises(PermissionDenied):
            self.enforce()

    def test_inactive_target_denied(self):
        self.target.is_active = False
        self.target.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_missing_target_denied(self):
        self.report.target_id = self.target.pk + 999999
        self.report.save(update_fields=["target_id"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_pending_report_denied(self):
        self.report.status = ModerationReport.Status.PENDING
        self.report.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_resolved_report_denied(self):
        self.report.status = ModerationReport.Status.RESOLVED
        self.report.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_non_user_report_denied(self):
        self.report.target_type = ModerationReport.TargetType.POST
        self.report.save(update_fields=["target_type"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_atomic_rollback_when_audit_creation_fails(self):
        with patch.object(
            ModerationAuditLog.objects,
            "create",
            side_effect=IntegrityError("Simulated audit failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.enforce()

        self.assertFalse(
            AccountRestriction.objects.filter(user=self.target).exists()
        )
        self.assertFalse(self.report.actions.exists())
        self.assertFalse(self.report.audit_events.exists())
