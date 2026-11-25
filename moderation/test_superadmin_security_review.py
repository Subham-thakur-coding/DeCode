"""Verify the approved superadmin malware incident review policy."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from moderation.models import (
    AccountRestriction,
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)
from moderation.permissions import can_review_report
from moderation.review_services import transition_report

User = get_user_model()


class SuperadminSecurityReviewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="security-admin@example.com",
            password="SyntheticTestPassword123!",
        )

        cls.user = User.objects.create_user(
            email="security-user@example.com",
            password="SyntheticTestPassword123!",
        )

    def setUp(self):
        self.report = ModerationReport.objects.create(
            origin=ModerationReport.Origin.SYSTEM,
            reporter=None,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.admin.pk,
            reason=ModerationReport.Reason.MALWARE,
            description="Controlled security policy test",
        )

    def transition(self, action, note=""):
        return transition_report(
            report_id=self.report.pk,
            moderator=self.admin,
            action=action,
            resolution_note=note,
        )

    def start(self):
        return self.transition("start")

    def test_superadmin_can_review_own_system_incident(self):
        self.assertTrue(
            can_review_report(self.admin, self.report)
        )

    def test_regular_user_cannot_review_incident(self):
        self.assertFalse(
            can_review_report(self.user, self.report)
        )

        with self.assertRaises(PermissionDenied):
            transition_report(
                report_id=self.report.pk,
                moderator=self.user,
                action="start",
            )

    def test_inactive_superadmin_denied(self):
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])

        self.assertFalse(
            can_review_report(self.admin, self.report)
        )

        with self.assertRaises(PermissionDenied):
            self.start()

    def test_manual_self_report_review_denied(self):
        report = ModerationReport.objects.create(
            reporter=self.admin,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.user.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        self.assertFalse(
            can_review_report(self.admin, report)
        )

        with self.assertRaises(PermissionDenied):
            transition_report(
                report_id=report.pk,
                moderator=self.admin,
                action="start",
            )

    def test_start_records_reviewer_and_audit(self):
        self.start()
        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )
        self.assertEqual(
            self.report.reviewed_by_id,
            self.admin.pk,
        )

        audit = ModerationAuditLog.objects.get(
            report=self.report,
            event_type="REPORT_REVIEW_STARTED",
        )

        self.assertEqual(audit.actor_id, self.admin.pk)

    def test_resolve_requires_explanation(self):
        self.start()

        for note in ("", "   ", "x" * 2001):
            with self.subTest(note_length=len(note)):
                with self.assertRaises(ValidationError):
                    self.transition("resolve", note)

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )

    def test_dismiss_requires_explanation(self):
        self.start()

        with self.assertRaises(ValidationError):
            self.transition("dismiss", "")

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )

    def test_resolve_records_explanation_and_audit(self):
        self.start()
        note = "Unsafe upload blocked. Source file reviewed."
        self.transition("resolve", note)

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.RESOLVED,
        )
        self.assertEqual(self.report.resolution_note, note)

        audit = ModerationAuditLog.objects.get(
            report=self.report,
            event_type="REPORT_RESOLVED",
        )

        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertEqual(
            audit.details["resolution_note"], note
        )

    def test_dismiss_records_explanation_and_audit(self):
        self.start()
        note = "Controlled false-positive review."
        self.transition("dismiss", note)

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.DISMISSED,
        )

        audit = ModerationAuditLog.objects.get(
            report=self.report,
            event_type="REPORT_DISMISSED",
        )

        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertEqual(
            audit.details["resolution_note"], note
        )

    def test_review_preserves_incident_identity(self):
        self.start()
        self.transition("resolve", "Review completed.")

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.origin,
            ModerationReport.Origin.SYSTEM,
        )
        self.assertEqual(
            self.report.reason,
            ModerationReport.Reason.MALWARE,
        )
        self.assertEqual(
            self.report.target_id, self.admin.pk
        )
        self.assertIsNone(self.report.reporter_id)

    def test_review_does_not_restrict_account(self):
        self.start()
        self.transition("resolve", "Review completed.")

        self.assertFalse(
            AccountRestriction.objects.filter(
                user=self.admin
            ).exists()
        )

        self.assertFalse(
            ModerationAction.objects.filter(
                report=self.report
            ).exists()
        )

        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertTrue(self.admin.is_superuser)

    def test_audit_failure_rolls_back_review(self):
        self.start()

        with patch(
            "moderation.review_services."
            "ModerationAuditLog.objects.create",
            side_effect=IntegrityError("Controlled audit failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.transition(
                    "resolve",
                    "Review completed.",
                )

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )
        self.assertEqual(self.report.resolution_note, "")

    def test_completed_report_cannot_be_reopened(self):
        self.start()
        self.transition("resolve", "Review completed.")

        with self.assertRaises(ValidationError):
            self.start()

    def test_http_superadmin_review_lifecycle(self):
        self.client.force_login(self.admin)

        start_url = reverse(
            "moderation:moderator_report_action",
            args=[self.report.pk, "start"],
        )

        resolve_url = reverse(
            "moderation:moderator_report_action",
            args=[self.report.pk, "resolve"],
        )

        response = self.client.post(start_url)
        self.assertEqual(response.status_code, 302)

        self.report.refresh_from_db()
        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )

        response = self.client.post(
            resolve_url,
            {"resolution_note": "Security review completed."},
        )

        self.assertEqual(response.status_code, 302)

        self.report.refresh_from_db()
        self.assertEqual(
            self.report.status,
            ModerationReport.Status.RESOLVED,
        )

        self.assertTrue(
            ModerationAuditLog.objects.filter(
                report=self.report,
                actor=self.admin,
                event_type="REPORT_RESOLVED",
            ).exists()
        )
