from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from moderation.forms import ModerationReportForm
from moderation.models import (
    ModerationAuditLog,
    ModerationReport,
)
from moderation.permissions import can_review_report
from moderation.review_services import transition_report


User = get_user_model()


class AutomatedReportModelTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.uploader = User.objects.create_user(
            email="scanner-uploader@example.com",
            password="Synthetic-Test-Password-123!",
        )

        cls.reporter = User.objects.create_user(
            email="scanner-reporter@example.com",
            password="Synthetic-Test-Password-123!",
        )

        cls.moderator = User.objects.create_superuser(
            email="scanner-moderator@example.com",
            password="Synthetic-Test-Password-123!",
        )

    def build_report(self, **overrides):

        values = {
            "origin": ModerationReport.Origin.SYSTEM,
            "reporter": None,
            "target_type": ModerationReport.TargetType.USER,
            "target_id": self.uploader.pk,
            "reason": ModerationReport.Reason.MALWARE,
            "description": "Synthetic malware detection.",
        }

        values.update(overrides)

        return ModerationReport(**values)

    def save_valid_report(self, **overrides):

        report = self.build_report(**overrides)
        report.full_clean()
        report.save()

        return report

    def assert_database_rejects(self, **overrides):

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                self.build_report(
                    **overrides
                ).save()

    def test_valid_automated_report(self):

        report = self.save_valid_report()

        self.assertIsNone(report.reporter_id)

        self.assertEqual(
            report.origin,
            ModerationReport.Origin.SYSTEM,
        )

        self.assertEqual(
            report.status,
            ModerationReport.Status.PENDING,
        )

    def test_existing_user_report_default(self):

        report = ModerationReport(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.uploader.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        report.full_clean()
        report.save()

        self.assertEqual(
            report.origin,
            ModerationReport.Origin.USER,
        )

    def test_system_report_rejects_human_reporter(self):

        report = self.build_report(
            reporter=self.reporter,
        )

        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_system_report_rejects_other_reason(self):

        report = self.build_report(
            reason=ModerationReport.Reason.SPAM,
        )

        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_system_report_rejects_non_user_target(self):

        report = self.build_report(
            target_type=ModerationReport.TargetType.POST,
        )

        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_user_report_requires_reporter(self):

        report = self.build_report(
            origin=ModerationReport.Origin.USER,
            reason=ModerationReport.Reason.SPAM,
        )

        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_user_report_cannot_claim_malware_reason(self):

        report = self.build_report(
            origin=ModerationReport.Origin.USER,
            reporter=self.reporter,
        )

        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_database_rejects_system_report_with_reporter(self):

        self.assert_database_rejects(
            reporter=self.reporter,
        )

    def test_database_rejects_system_report_with_other_reason(self):

        self.assert_database_rejects(
            reason=ModerationReport.Reason.SPAM,
        )

    def test_database_rejects_system_report_with_post_target(self):

        self.assert_database_rejects(
            target_type=ModerationReport.TargetType.POST,
        )

    def test_database_rejects_user_report_without_reporter(self):

        self.assert_database_rejects(
            origin=ModerationReport.Origin.USER,
            reason=ModerationReport.Reason.SPAM,
        )

    def test_database_rejects_user_generated_malware_report(self):

        self.assert_database_rejects(
            origin=ModerationReport.Origin.USER,
            reporter=self.reporter,
        )

    def test_database_rejects_unknown_origin(self):

        self.assert_database_rejects(
            origin="UNKNOWN",
        )

    def test_public_form_excludes_malware_reason(self):

        form = ModerationReportForm()

        choices = dict(
            form.fields["reason"].choices
        )

        self.assertNotIn(
            ModerationReport.Reason.MALWARE,
            choices,
        )

    def test_public_form_rejects_malware_reason(self):

        form = ModerationReportForm(
            data={
                "reason": ModerationReport.Reason.MALWARE,
                "description": "Invalid manual report.",
            }
        )

        self.assertFalse(form.is_valid())

    def test_system_audit_actor_can_be_null(self):

        report = self.save_valid_report()

        event = ModerationAuditLog.objects.create(
            actor=None,
            report=report,
            event_type="MALWARE_UPLOAD_BLOCKED",
            details={
                "status": "INFECTED",
            },
        )

        self.assertIsNone(event.actor_id)
        self.assertIn("SYSTEM", str(event))

    def test_existing_human_audit_actor_preserved(self):

        event = ModerationAuditLog.objects.create(
            actor=self.moderator,
            event_type="TEST_HUMAN_EVENT",
            details={},
        )

        self.assertEqual(
            event.actor_id,
            self.moderator.pk,
        )

    def test_authorized_moderator_can_review_system_report(self):

        report = self.save_valid_report()

        self.assertTrue(
            can_review_report(
                self.moderator,
                report,
            )
        )

    def test_regular_user_cannot_review_system_report(self):

        report = self.save_valid_report()

        self.assertFalse(
            can_review_report(
                self.uploader,
                report,
            )
        )

    def test_existing_self_review_protection(self):

        report = self.save_valid_report(
            origin=ModerationReport.Origin.USER,
            reporter=self.moderator,
            reason=ModerationReport.Reason.SPAM,
        )

        self.assertFalse(
            can_review_report(
                self.moderator,
                report,
            )
        )

    def test_system_report_review_lifecycle(self):

        report = self.save_valid_report()

        transition_report(
            report_id=report.pk,
            moderator=self.moderator,
            action="start",
        )

        report.refresh_from_db()

        self.assertEqual(
            report.status,
            ModerationReport.Status.IN_REVIEW,
        )

        transition_report(
            report_id=report.pk,
            moderator=self.moderator,
            action="dismiss",
            resolution_note="Synthetic review completed.",
        )

        report.refresh_from_db()

        self.assertEqual(
            report.status,
            ModerationReport.Status.DISMISSED,
        )
