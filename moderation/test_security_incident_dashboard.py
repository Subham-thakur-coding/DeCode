"""Dashboard integration tests for automated security reports."""

import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from moderation.models import (
    AccountRestriction,
    ModerationReport,
)

User = get_user_model()


class SecurityIncidentDashboardTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.uploader = User.objects.create_user(
            email="security-uploader@example.com",
            password="TestPassword123!",
        )

        cls.moderator = User.objects.create_user(
            email="security-moderator@example.com",
            password="TestPassword123!",
        )

        cls.staff = User.objects.create_user(
            email="security-staff@example.com",
            password="TestPassword123!",
            is_staff=True,
        )

        cls.moderator.user_permissions.add(
            Permission.objects.get(
                codename="review_reports",
                content_type__app_label="moderation",
            )
        )

        cls.incident = ModerationReport.objects.create(
            origin=ModerationReport.Origin.SYSTEM,
            reporter=None,
            target_type=ModerationReport.TargetType.USER,
            target_id=cls.uploader.pk,
            reason=ModerationReport.Reason.MALWARE,
            description="Blocked unsafe upload",
            evidence_snapshot=json.dumps({
                "upload_source": "WORKSPACE_RESOURCE",
                "scan_status": "INFECTED",
                "signature": "Synthetic-Test-Signature",
                "sha256": "a" * 64,
                "size_bytes": 128,
                "upload_outcome": "BLOCKED",
            }),
        )

        cls.manual_report = ModerationReport.objects.create(
            reporter=cls.uploader,
            target_type=ModerationReport.TargetType.POST,
            target_id=123,
            reason=ModerationReport.Reason.SPAM,
            description="Manual spam report",
        )

    def setUp(self):
        self.dashboard = reverse(
            "moderation:moderator_dashboard"
        )

        self.detail = reverse(
            "moderation:moderator_report_detail",
            args=[self.incident.pk],
        )

        self.client.force_login(self.moderator)

    def report_ids(self, response):
        self.assertEqual(response.status_code, 200)
        return {
            report.pk
            for report in response.context["page_obj"]
        }

    def test_system_report_visible(self):
        response = self.client.get(self.dashboard)
        self.assertContains(response, "Automated security system")
        self.assertContains(response, "Malware detection")
        self.assertIn(self.incident.pk, self.report_ids(response))

    def test_manual_report_preserved(self):
        response = self.client.get(self.dashboard)
        self.assertContains(response, self.uploader.email)
        self.assertIn(self.manual_report.pk, self.report_ids(response))

    def test_system_origin_filter(self):
        response = self.client.get(
            self.dashboard, {"origin": "SYSTEM"}
        )
        self.assertEqual(
            self.report_ids(response), {self.incident.pk}
        )

    def test_user_origin_filter(self):
        response = self.client.get(
            self.dashboard, {"origin": "USER"}
        )
        self.assertEqual(
            self.report_ids(response), {self.manual_report.pk}
        )

    def test_invalid_origin_filter(self):
        response = self.client.get(
            self.dashboard, {"origin": "INVALID"}
        )
        self.assertEqual(
            self.report_ids(response),
            {self.incident.pk, self.manual_report.pk},
        )

    def test_combined_origin_status_filters(self):
        response = self.client.get(
            self.dashboard,
            {"origin": "SYSTEM", "status": "PENDING"},
        )
        self.assertEqual(
            self.report_ids(response), {self.incident.pk}
        )

        response = self.client.get(
            self.dashboard,
            {"origin": "SYSTEM", "status": "RESOLVED"},
        )
        self.assertEqual(self.report_ids(response), set())

    def test_system_search(self):
        response = self.client.get(
            self.dashboard,
            {"q": "automated security system"},
        )
        self.assertEqual(
            self.report_ids(response), {self.incident.pk}
        )

    def test_malware_search(self):
        response = self.client.get(
            self.dashboard, {"q": "malware"}
        )
        self.assertEqual(
            self.report_ids(response), {self.incident.pk}
        )

    def test_large_numeric_search_is_safe(self):
        response = self.client.get(
            self.dashboard, {"q": "9" * 100}
        )
        self.assertEqual(response.status_code, 200)

    def test_queue_does_not_expose_detection_metadata(self):
        response = self.client.get(self.dashboard)
        self.assertNotContains(
            response, "Synthetic-Test-Signature"
        )
        self.assertNotContains(response, "a" * 64)

    def test_detail_displays_security_metadata(self):
        response = self.client.get(self.detail)
        self.assertContains(response, "Automated security system")
        self.assertContains(response, "Automated security incident")
        self.assertContains(response, "Security detection metadata")
        self.assertContains(response, "WORKSPACE_RESOURCE")
        self.assertContains(response, "INFECTED")
        self.assertContains(response, "Synthetic-Test-Signature")
        self.assertContains(response, "a" * 64)
        self.assertContains(response, "BLOCKED")

    def test_regular_user_cannot_access_incidents(self):
        self.client.force_login(self.uploader)
        self.assertEqual(
            self.client.get(self.dashboard).status_code, 403
        )
        self.assertEqual(
            self.client.get(self.detail).status_code, 403
        )

    def test_staff_without_permission_denied(self):
        self.client.force_login(self.staff)
        self.assertEqual(
            self.client.get(self.dashboard).status_code, 403
        )
        self.assertEqual(
            self.client.get(self.detail).status_code, 403
        )

    def test_anonymous_user_redirected(self):
        self.client.logout()
        self.assertEqual(
            self.client.get(self.dashboard).status_code, 302
        )
        self.assertEqual(
            self.client.get(self.detail).status_code, 302
        )

    def test_dashboard_and_detail_are_read_only(self):
        self.client.get(self.dashboard)
        self.client.get(self.detail)

        self.incident.refresh_from_db()

        self.assertEqual(
            self.incident.status,
            ModerationReport.Status.PENDING,
        )
        self.assertIsNone(self.incident.reviewed_by)
        self.assertFalse(self.incident.actions.exists())
        self.assertFalse(self.incident.audit_events.exists())
        self.assertFalse(AccountRestriction.objects.exists())

    def test_pagination_retains_origin_filter(self):
        for index in range(21):
            ModerationReport.objects.create(
                origin=ModerationReport.Origin.SYSTEM,
                reporter=None,
                target_type=ModerationReport.TargetType.USER,
                target_id=self.uploader.pk,
                reason=ModerationReport.Reason.MALWARE,
                description=f"Security incident {index}",
            )

        response = self.client.get(
            self.dashboard,
            {"origin": "SYSTEM", "status": "PENDING"},
        )

        self.assertContains(response, "origin=SYSTEM")
        self.assertTrue(response.context["page_obj"].has_next())

        response = self.client.get(
            self.dashboard,
            {"origin": "SYSTEM", "page": 2},
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            all(
                report.origin == ModerationReport.Origin.SYSTEM
                for report in response.context["page_obj"]
            )
        )
