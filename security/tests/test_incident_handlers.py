from dataclasses import replace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import RequestFactory, TestCase

from moderation.models import (
    ModerationAuditLog,
    ModerationReport,
)
from notifications.models import Notification

from security.incident_handlers import (
    handle_upload_rejection,
)
from security.incidents import UploadIncidentSource
from security.results import ScanResult, ScanStatus


class UploadIncidentHandlerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email="incident-handler@example.com",
            password="Synthetic-Test-Password-123!",
        )

    def setUp(self):
        self.request = RequestFactory().post("/")
        self.request.user = self.user

        self.result = ScanResult(
            status=ScanStatus.INFECTED,
            backend="controlled-test",
            reason_code="MALWARE_DETECTED",
            sha256="a" * 64,
            size_bytes=68,
            signature="Synthetic.Test.Signature",
        )

    def handle(self, **overrides):
        values = {
            "request": self.request,
            "source": UploadIncidentSource.PROFILE_AVATAR,
            "result": self.result,
        }
        values.update(overrides)

        return handle_upload_rejection(**values)

    def test_threat_creates_incident(self):
        report = self.handle()

        self.assertIsNotNone(report)
        self.assertEqual(report.target_id, self.user.pk)
        self.assertEqual(ModerationReport.objects.count(), 1)
        self.assertEqual(ModerationAuditLog.objects.count(), 1)
        self.assertEqual(Notification.objects.count(), 1)

    def test_suspicious_creates_incident(self):
        result = replace(
            self.result,
            status=ScanStatus.SUSPICIOUS,
            reason_code="SUSPICIOUS_CONTENT",
        )
        self.assertIsNotNone(
            self.handle(result=result)
        )

    def test_no_result_creates_no_incident(self):
        self.assertIsNone(
            self.handle(result=None)
        )
        self.assertFalse(
            ModerationReport.objects.exists()
        )

    def test_clean_creates_no_incident(self):
        result = replace(
            self.result,
            status=ScanStatus.CLEAN,
            reason_code="SCAN_CLEAN",
            signature="",
        )
        self.assertIsNone(
            self.handle(result=result)
        )
        self.assertFalse(
            Notification.objects.exists()
        )

    def test_operational_errors_create_no_incident(self):
        for reason in (
            "SCANNER_UNAVAILABLE",
            "SCANNER_TIMEOUT",
            "SCANNER_PROTOCOL_ERROR",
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
                    self.handle(result=result)
                )

        self.assertFalse(
            ModerationReport.objects.exists()
        )

    def test_same_request_does_not_duplicate_incident(self):
        self.handle()
        self.assertIsNone(self.handle())

        self.assertEqual(
            ModerationReport.objects.count(),
            1,
        )
        self.assertEqual(
            Notification.objects.count(),
            1,
        )

    def test_separate_requests_create_separate_incidents(self):
        self.handle()

        request = RequestFactory().post("/")
        request.user = self.user

        self.handle(request=request)

        self.assertEqual(
            ModerationReport.objects.count(),
            2,
        )

    def test_all_sources_supported(self):
        for source in UploadIncidentSource:
            self.assertIsNotNone(
                self.handle(source=source)
            )

        self.assertEqual(
            ModerationReport.objects.count(),
            len(UploadIncidentSource),
        )

    def test_persistence_failure_is_contained(self):
        with patch(
            "security.incident_handlers.record_upload_incident",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.assertIsNone(self.handle())

        self.assertFalse(
            ModerationReport.objects.exists()
        )

    def test_notification_failure_rolls_back_incident(self):
        with patch(
            "security.incident_notifications.create_notification",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.assertIsNone(self.handle())

        self.assertFalse(
            ModerationReport.objects.exists()
        )
        self.assertFalse(
            ModerationAuditLog.objects.exists()
        )
        self.assertFalse(
            Notification.objects.exists()
        )

    def test_invalid_source_creates_no_incident(self):
        with self.assertLogs(
            "security.incident_handlers",
            level="ERROR",
        ):
            self.assertIsNone(
                self.handle(source="INVALID")
            )

        self.assertFalse(
            ModerationReport.objects.exists()
        )
