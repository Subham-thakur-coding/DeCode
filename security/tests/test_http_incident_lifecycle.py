"""HTTP lifecycle verification for automatic upload incidents."""

import json
from unittest.mock import patch

from django.db import IntegrityError
from django.urls import reverse

from moderation.models import (
    ModerationReport,
    ModerationAuditLog,
    ModerationAction,
    AccountRestriction,
)

from notifications.models import Notification

from profiles.test_admin_avatar_security import (
    AdminAvatarSecurityTests as AdminBase,
)

from profiles.test_avatar_http_security import (
    AvatarHTTPSecurityTests as ProfileBase,
)

from support.test_screenshot_enforcement import (
    ScreenshotEnforcementTests as SupportBase,
)

from workspace.tests.test_resource_malware_enforcement import (
    WorkspaceMalwareEnforcementTests as WorkspaceBase,
)

from security.results import ScanStatus


class IncidentAssertions:

    def assert_incident(self, uploader, source, status):

        report = ModerationReport.objects.get(
            origin=ModerationReport.Origin.SYSTEM,
            reason=ModerationReport.Reason.MALWARE,
        )

        self.assertEqual(
            report.target_type,
            ModerationReport.TargetType.USER,
        )

        self.assertEqual(report.target_id, uploader.pk)
        self.assertIsNone(report.reporter_id)

        self.assertEqual(
            report.status,
            ModerationReport.Status.PENDING,
        )

        metadata = json.loads(report.evidence_snapshot)

        self.assertEqual(
            metadata["upload_source"],
            source,
        )

        self.assertEqual(
            metadata["scan_status"],
            status.value,
        )

        self.assertEqual(
            metadata["reported_user_id"],
            uploader.pk,
        )

        self.assertEqual(
            metadata["upload_outcome"],
            "BLOCKED",
        )

        self.assertRegex(
            metadata["sha256"],
            r"^[a-f0-9]{64}$",
        )

        self.assertGreater(
            metadata["size_bytes"],
            0,
        )

        audit = ModerationAuditLog.objects.get(
            report=report,
            event_type="MALWARE_UPLOAD_BLOCKED",
        )

        self.assertIsNone(audit.actor_id)
        self.assertEqual(audit.details, metadata)

        notification = Notification.objects.get(
            event_key=f"security:upload-incident:{report.pk}",
        )

        self.assertEqual(
            notification.recipient_id,
            uploader.pk,
        )

        self.assertIsNone(notification.actor_id)
        self.assertFalse(notification.is_read)

        self.assertEqual(
            notification.notification_type,
            Notification.Type.SYSTEM,
        )

        self.assertFalse(
            ModerationAction.objects.filter(
                report=report,
            ).exists()
        )

        self.assertFalse(
            AccountRestriction.objects.exists()
        )

        return report

    def assert_no_incident(self):

        self.assertFalse(
            ModerationReport.objects.filter(
                origin=ModerationReport.Origin.SYSTEM,
            ).exists()
        )

        self.assertFalse(
            ModerationAuditLog.objects.filter(
                event_type="MALWARE_UPLOAD_BLOCKED",
            ).exists()
        )

        self.assertFalse(
            Notification.objects.filter(
                event_key__startswith="security:upload-incident:",
            ).exists()
        )


class ProfileIncidentHTTPTests(
    IncidentAssertions,
    ProfileBase,
):

    def test_lifecycle_infected(self):

        self.test_infected_upload_never_reaches_storage()

        self.assert_incident(
            self.user,
            "PROFILE_AVATAR",
            ScanStatus.INFECTED,
        )

    def test_lifecycle_suspicious(self):

        self.test_suspicious_upload_never_reaches_storage()

        self.assert_incident(
            self.user,
            "PROFILE_AVATAR",
            ScanStatus.SUSPICIOUS,
        )

    def test_lifecycle_outage(self):

        self.test_scanner_unavailable_never_reaches_storage()
        self.assert_no_incident()

    def test_lifecycle_persistence_failure(self):

        with patch(
            "security.incident_notifications.create_notification",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.test_infected_upload_never_reaches_storage()

        self.assert_no_incident()


class AdminIncidentHTTPTests(
    IncidentAssertions,
    AdminBase,
):

    def test_lifecycle_infected(self):

        self.test_infected_avatar_rejected_for_superadmin()

        self.assert_incident(
            self.superadmin,
            "ADMIN_AVATAR",
            ScanStatus.INFECTED,
        )

    def test_lifecycle_suspicious(self):

        self.test_suspicious_avatar_rejected_for_superadmin()

        self.assert_incident(
            self.superadmin,
            "ADMIN_AVATAR",
            ScanStatus.SUSPICIOUS,
        )

    def test_lifecycle_outage(self):

        self.test_scanner_unavailable_fails_closed()
        self.assert_no_incident()

    def test_lifecycle_persistence_failure(self):

        with patch(
            "security.incident_notifications.create_notification",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.test_infected_avatar_rejected_for_superadmin()

        self.assert_no_incident()


class SupportIncidentHTTPTests(
    IncidentAssertions,
    SupportBase,
):

    def test_lifecycle_infected(self):

        self.test_infected_screenshot_blocked()

        self.assert_incident(
            self.user,
            "SUPPORT_SCREENSHOT",
            ScanStatus.INFECTED,
        )

    def test_lifecycle_suspicious(self):

        self.test_suspicious_screenshot_blocked()

        self.assert_incident(
            self.user,
            "SUPPORT_SCREENSHOT",
            ScanStatus.SUSPICIOUS,
        )

    def test_lifecycle_outage(self):

        self.test_scanner_unavailable_blocks_upload()
        self.assert_no_incident()

    def test_lifecycle_persistence_failure(self):

        with patch(
            "security.incident_notifications.create_notification",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.test_infected_screenshot_blocked()

        self.assert_no_incident()


class WorkspaceIncidentHTTPTests(
    IncidentAssertions,
    WorkspaceBase,
):

    def submit_http_upload(self):

        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "workspace:resource_upload",
                kwargs={"slug": self.project.slug},
            ),
            {
                "title": "HTTP security lifecycle test",
                "uploaded_file": self.make_upload(),
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "uploaded_file",
            response.context["form"].errors,
        )

        self.scanner.assert_called_once()
        self.assert_no_upload()

        return response

    def test_lifecycle_infected(self):

        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
        )

        self.submit_http_upload()

        self.assert_incident(
            self.owner,
            "WORKSPACE_RESOURCE",
            ScanStatus.INFECTED,
        )

    def test_lifecycle_suspicious(self):

        self.reject(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
        )

        self.submit_http_upload()

        self.assert_incident(
            self.owner,
            "WORKSPACE_RESOURCE",
            ScanStatus.SUSPICIOUS,
        )

    def test_lifecycle_outage(self):

        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        self.submit_http_upload()
        self.assert_no_incident()

    def test_lifecycle_persistence_failure(self):

        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
        )

        with patch(
            "security.incident_notifications.create_notification",
            side_effect=IntegrityError("Synthetic failure"),
        ):
            with self.assertLogs(
                "security.incident_handlers",
                level="ERROR",
            ):
                self.submit_http_upload()

        self.assert_no_incident()


# Avoid rediscovering the imported base test classes
# when loading this module as a test suite.

del AdminBase
del ProfileBase
del SupportBase
del WorkspaceBase


def load_tests(loader, standard_tests, pattern):
    """Discover explicit lifecycle scenarios only.

    Inherited HTTP tests remain available as fixture helpers.
    Their original modules already execute those tests.
    """
    import unittest

    suite = unittest.TestSuite()

    for test_class in (
        ProfileIncidentHTTPTests,
        AdminIncidentHTTPTests,
        SupportIncidentHTTPTests,
        WorkspaceIncidentHTTPTests,
    ):
        for name in loader.getTestCaseNames(test_class):
            if name.startswith("test_lifecycle_"):
                suite.addTest(test_class(name))

    return suite
