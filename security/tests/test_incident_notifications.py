from dataclasses import replace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from moderation.models import (
    ModerationAuditLog,
    ModerationReport,
)

from notifications.models import Notification
from notifications.services import (
    get_user_notifications,
    get_unread_count,
)

from security.incident_notifications import (
    SECURITY_WARNING_TITLE,
    SECURITY_WARNING_MESSAGE,
    notify_upload_incident,
)

from security.incidents import (
    UploadIncidentSource,
    record_upload_incident,
)

from security.results import ScanResult, ScanStatus


User = get_user_model()


class IncidentNotificationTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.uploader = User.objects.create_user(
            email="warning-uploader@example.com",
            password="Synthetic-Test-Password-123!",
        )

        cls.other_user = User.objects.create_user(
            email="warning-other@example.com",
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

    def test_infected_upload_creates_notification(self):

        report = self.record()

        notification = Notification.objects.get(
            recipient=self.uploader,
        )

        self.assertEqual(
            notification.event_key,
            f"security:upload-incident:{report.pk}",
        )

        self.assertEqual(
            notification.notification_type,
            Notification.Type.SYSTEM,
        )

    def test_suspicious_upload_creates_notification(self):

        result = replace(
            self.result,
            status=ScanStatus.SUSPICIOUS,
            reason_code="SUSPICIOUS_CONTENT",
        )

        self.record(result=result)

        self.assertEqual(
            Notification.objects.count(),
            1,
        )

    def test_clean_upload_creates_no_notification(self):

        result = replace(
            self.result,
            status=ScanStatus.CLEAN,
            reason_code="SCAN_CLEAN",
            signature="",
        )

        self.assertIsNone(
            self.record(result=result)
        )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_scanner_errors_create_no_notification(self):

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
                    self.record(result=result)
                )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_notification_is_unread(self):

        self.record()

        notification = Notification.objects.get()

        self.assertFalse(notification.is_read)
        self.assertIsNone(notification.read_at)

        self.assertEqual(
            get_unread_count(self.uploader),
            1,
        )

    def test_notification_has_no_human_actor(self):

        self.record()

        self.assertIsNone(
            Notification.objects.get().actor_id
        )

    def test_notification_uses_approved_warning(self):

        self.record()

        notification = Notification.objects.get()

        self.assertEqual(
            notification.title,
            SECURITY_WARNING_TITLE,
        )

        self.assertEqual(
            notification.message,
            SECURITY_WARNING_MESSAGE,
        )

    def test_notification_excludes_sensitive_metadata(self):

        self.record()

        notification = Notification.objects.get()

        content = (
            notification.title
            + notification.message
            + notification.target_url
        )

        for value in (
            self.result.sha256,
            self.result.signature,
            self.result.backend,
            self.uploader.email,
        ):

            self.assertNotIn(
                value,
                content,
            )

        self.assertEqual(
            notification.target_url,
            "",
        )

    def test_notification_is_recipient_specific(self):

        self.record()

        self.assertEqual(
            get_user_notifications(
                self.uploader
            ).count(),
            1,
        )

        self.assertEqual(
            get_user_notifications(
                self.other_user
            ).count(),
            0,
        )

    def test_duplicate_incident_notification_prevented(self):

        report = self.record()

        notification, created = notify_upload_incident(
            report=report,
        )

        self.assertFalse(created)

        self.assertEqual(
            Notification.objects.count(),
            1,
        )

        self.assertEqual(
            notification.recipient_id,
            self.uploader.pk,
        )

    def test_separate_attempts_create_separate_warnings(self):

        self.record()
        self.record()

        self.assertEqual(
            Notification.objects.count(),
            2,
        )

        self.assertEqual(
            ModerationReport.objects.count(),
            2,
        )

    def test_all_upload_sources_receive_warning(self):

        for source in UploadIncidentSource:

            with self.subTest(source=source):

                self.record(source=source)

        self.assertEqual(
            Notification.objects.count(),
            len(UploadIncidentSource),
        )

    def test_admin_upload_notifies_actual_uploader(self):

        administrator = User.objects.create_superuser(
            email="warning-admin@example.com",
            password="Synthetic-Test-Password-123!",
        )

        self.record(
            uploader=administrator,
            source=UploadIncidentSource.ADMIN_AVATAR,
        )

        notification = Notification.objects.get()

        self.assertEqual(
            notification.recipient_id,
            administrator.pk,
        )

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.uploader,
            ).exists()
        )

    def test_unsaved_report_rejected(self):

        with self.assertRaises(ValidationError):

            notify_upload_incident(
                report=ModerationReport()
            )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_manual_report_rejected(self):

        report = ModerationReport.objects.create(
            reporter=self.other_user,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.uploader.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        with self.assertRaises(ValidationError):

            notify_upload_incident(
                report=report,
            )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_forged_recipient_is_ignored(self):

        report = self.record()

        report.target_id = self.other_user.pk

        notification, created = notify_upload_incident(
            report=report,
        )

        self.assertFalse(created)

        self.assertEqual(
            notification.recipient_id,
            self.uploader.pk,
        )

    def test_notification_failure_rolls_back_incident(self):

        with patch(
            "security.incident_notifications."
            "create_notification",
            side_effect=IntegrityError(
                "Synthetic notification failure"
            ),
        ):

            with self.assertRaises(IntegrityError):
                self.record()

        self.assertFalse(
            ModerationReport.objects.exists()
        )

        self.assertFalse(
            ModerationAuditLog.objects.exists()
        )

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_audit_failure_creates_no_notification(self):

        with patch(
            "security.incidents."
            "ModerationAuditLog.objects.create",
            side_effect=IntegrityError(
                "Synthetic audit failure"
            ),
        ):

            with self.assertRaises(IntegrityError):
                self.record()

        self.assertFalse(
            Notification.objects.exists()
        )

    def test_uploader_can_mark_warning_read(self):

        self.record()

        notification = Notification.objects.get()

        self.client.force_login(self.uploader)

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        notification.refresh_from_db()

        self.assertTrue(notification.is_read)

    def test_other_user_cannot_mark_warning_read(self):

        self.record()

        notification = Notification.objects.get()

        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertEqual(
            response.status_code,
            404,
        )

        notification.refresh_from_db()

        self.assertFalse(notification.is_read)

    def test_notification_center_displays_warning(self):

        self.record()

        self.client.force_login(self.uploader)

        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertContains(
            response,
            SECURITY_WARNING_TITLE,
        )

    def test_other_user_cannot_see_warning(self):

        self.record()

        self.client.force_login(self.other_user)

        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertNotContains(
            response,
            SECURITY_WARNING_TITLE,
        )
