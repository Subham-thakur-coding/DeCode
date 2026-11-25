import json
from dataclasses import replace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from moderation.models import (
    AccountRestriction,
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)
from moderation.services import submit_report

from security.incidents import (
    INCIDENT_EVENT,
    UploadIncidentSource,
    record_upload_incident,
)
from security.results import ScanResult, ScanStatus


User = get_user_model()


class UploadIncidentTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.uploader = User.objects.create_user(
            email="incident-uploader@example.com",
            password="Synthetic-Test-Password-123!",
        )

        cls.other_user = User.objects.create_user(
            email="incident-other@example.com",
            password="Synthetic-Test-Password-123!",
        )

    def setUp(self):

        self.result = ScanResult(
            status=ScanStatus.INFECTED,
            backend="controlled-test",
            reason_code="MALWARE_DETECTED",
            sha256="a" * 64,
            size_bytes=68,
            signature="Synthetic.Test.Signature",
        )

    def record(self, **overrides):

        values = {
            "uploader": self.uploader,
            "source": UploadIncidentSource.PROFILE_AVATAR,
            "result": self.result,
        }

        values.update(overrides)

        return record_upload_incident(**values)

    def assert_no_incidents(self):

        self.assertEqual(
            ModerationReport.objects.count(),
            0,
        )

        self.assertEqual(
            ModerationAuditLog.objects.count(),
            0,
        )

    def test_infected_upload_creates_report(self):

        report = self.record()

        self.assertEqual(
            report.origin,
            ModerationReport.Origin.SYSTEM,
        )

        self.assertEqual(
            report.reason,
            ModerationReport.Reason.MALWARE,
        )

        self.assertEqual(
            report.status,
            ModerationReport.Status.PENDING,
        )

        self.assertIsNone(report.reporter_id)
        self.assertIsNone(report.reviewed_by_id)

        self.assertEqual(
            report.target_id,
            self.uploader.pk,
        )

    def test_suspicious_upload_creates_report(self):

        result = replace(
            self.result,
            status=ScanStatus.SUSPICIOUS,
            reason_code="SUSPICIOUS_CONTENT",
        )

        report = self.record(result=result)

        self.assertIsNotNone(report)

        self.assertEqual(
            json.loads(
                report.evidence_snapshot
            )["scan_status"],
            "SUSPICIOUS",
        )

    def test_clean_upload_does_not_create_report(self):

        result = replace(
            self.result,
            status=ScanStatus.CLEAN,
            reason_code="SCAN_CLEAN",
            signature="",
        )

        self.assertIsNone(
            self.record(result=result)
        )

        self.assert_no_incidents()

    def test_operational_errors_do_not_create_reports(self):

        for reason in (
            "SCANNER_UNAVAILABLE",
            "SCANNER_TIMEOUT",
            "SCANNER_PROTOCOL_ERROR",
            "SCANNER_CONFIGURATION_ERROR",
            "UPLOAD_INSPECTION_FAILED",
        ):

            with self.subTest(reason=reason):

                result = replace(
                    self.result,
                    status=ScanStatus.ERROR,
                    reason_code=reason,
                    signature="",
                )

                self.assertIsNone(
                    self.record(result=result)
                )

        self.assert_no_incidents()

    def test_all_upload_sources_supported(self):

        for source in UploadIncidentSource:

            with self.subTest(source=source):

                report = self.record(source=source)

                evidence = json.loads(
                    report.evidence_snapshot
                )

                self.assertEqual(
                    evidence["upload_source"],
                    source.value,
                )

        self.assertEqual(
            ModerationReport.objects.count(),
            4,
        )

    def test_unknown_source_rejected(self):

        with self.assertRaises(ValidationError):

            self.record(source="UNKNOWN")

        self.assert_no_incidents()

    def test_invalid_result_rejected(self):

        with self.assertRaises(ValidationError):

            self.record(
                result={"status": "INFECTED"}
            )

        self.assert_no_incidents()

    def test_anonymous_uploader_rejected(self):

        with self.assertRaises(ValidationError):

            self.record(
                uploader=AnonymousUser()
            )

        self.assert_no_incidents()

    def test_unsaved_uploader_rejected(self):

        with self.assertRaises(ValidationError):

            self.record(
                uploader=User(
                    email="unsaved@example.com"
                )
            )

        self.assert_no_incidents()

    def test_inactive_uploader_rejected(self):

        User.objects.filter(
            pk=self.uploader.pk
        ).update(is_active=False)

        with self.assertRaises(ValidationError):

            self.record()

        self.assert_no_incidents()

    def test_missing_uploader_rejected(self):

        missing = User(
            pk=999999999,
            email="missing@example.com",
            is_active=True,
        )

        with self.assertRaises(ValidationError):

            self.record(uploader=missing)

        self.assert_no_incidents()

    def test_missing_fingerprint_rejected(self):

        result = replace(
            self.result,
            sha256="",
        )

        with self.assertRaises(ValidationError):

            self.record(result=result)

        self.assert_no_incidents()

    def test_zero_size_rejected(self):

        result = replace(
            self.result,
            size_bytes=0,
        )

        with self.assertRaises(ValidationError):

            self.record(result=result)

        self.assert_no_incidents()

    def test_metadata_contains_only_approved_fields(self):

        report = self.record()

        evidence = json.loads(
            report.evidence_snapshot
        )

        self.assertEqual(
            set(evidence),
            {
                "schema_version",
                "target_type",
                "target_id",
                "reported_user_id",
                "upload_source",
                "scan_status",
                "reason_code",
                "scanner_backend",
                "signature",
                "sha256",
                "size_bytes",
                "upload_outcome",
            },
        )

        self.assertEqual(
            evidence["sha256"],
            self.result.sha256,
        )

        self.assertEqual(
            evidence["size_bytes"],
            68,
        )

        self.assertEqual(
            evidence["upload_outcome"],
            "BLOCKED",
        )

        self.assertNotIn(
            self.uploader.email,
            report.evidence_snapshot,
        )

    def test_system_audit_record_created(self):

        report = self.record()

        event = ModerationAuditLog.objects.get(
            report=report,
        )

        self.assertIsNone(event.actor_id)

        self.assertEqual(
            event.event_type,
            INCIDENT_EVENT,
        )

        self.assertEqual(
            event.details,
            json.loads(report.evidence_snapshot),
        )

    def test_audit_failure_rolls_back_report(self):

        with patch(
            "security.incidents."
            "ModerationAuditLog.objects.create",
            side_effect=IntegrityError(
                "Synthetic audit failure"
            ),
        ):

            with self.assertRaises(IntegrityError):

                self.record()

        self.assert_no_incidents()

    def test_report_failure_creates_no_audit(self):

        with patch(
            "security.incidents."
            "ModerationReport.save",
            side_effect=IntegrityError(
                "Synthetic report failure"
            ),
        ):

            with self.assertRaises(IntegrityError):

                self.record()

        self.assert_no_incidents()

    def test_no_automatic_account_restriction(self):

        self.record()

        self.assertEqual(
            AccountRestriction.objects.count(),
            0,
        )

        self.assertEqual(
            ModerationAction.objects.count(),
            0,
        )

        self.uploader.refresh_from_db()

        self.assertTrue(
            self.uploader.is_active
        )

    def test_separate_upload_attempts_create_separate_reports(self):

        first = self.record()
        second = self.record()

        self.assertNotEqual(
            first.pk,
            second.pk,
        )

        self.assertEqual(
            ModerationAuditLog.objects.count(),
            2,
        )

    def test_manual_service_rejects_malware_reason(self):

        with self.assertRaises(ValidationError):

            submit_report(
                reporter=self.other_user,
                target_type=ModerationReport.TargetType.USER,
                target_id=self.uploader.pk,
                reason=ModerationReport.Reason.MALWARE,
            )

        self.assert_no_incidents()

    def test_existing_manual_reports_still_work(self):

        report = submit_report(
            reporter=self.other_user,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.uploader.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        self.assertEqual(
            report.origin,
            ModerationReport.Origin.USER,
        )

        self.assertEqual(
            report.reporter_id,
            self.other_user.pk,
        )
