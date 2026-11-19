from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from moderation.models import ModerationReport

User = get_user_model()


class ModeratorReportDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(email="detail-reporter@example.com", password="TestPassword123!")
        cls.moderator = User.objects.create_user(email="detail-moderator@example.com", password="TestPassword123!")
        cls.other = User.objects.create_user(email="detail-other@example.com", password="TestPassword123!")
        cls.staff = User.objects.create_user(email="detail-staff@example.com", password="TestPassword123!", is_staff=True)
        cls.superuser = User.objects.create_superuser(email="detail-superuser@example.com", password="TestPassword123!")
        permission = Permission.objects.get(codename="review_reports", content_type__app_label="moderation")
        cls.moderator.user_permissions.add(permission)
        cls.reporter.user_permissions.add(permission)
        cls.report = ModerationReport.objects.create(
            reporter=cls.reporter, target_type=ModerationReport.TargetType.MESSAGE,
            target_id=42, reason=ModerationReport.Reason.HARASSMENT,
            description="Reported message",
            evidence_snapshot='{"body": "Evidence only", "conversation_id": 10}',
        )

    def setUp(self):
        self.url = reverse("moderation:moderator_report_detail", args=[self.report.pk])

    def test_anonymous_redirected(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_regular_user_denied(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_staff_without_permission_denied(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_reporter_cannot_review_own_report(self):
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_authorized_moderator_sees_snapshot(self):
        self.client.force_login(self.moderator)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "moderation/moderator_report_detail.html")
        self.assertContains(response, "Evidence only")
        self.assertContains(response, "Reported message")

    def test_superuser_can_view_report(self):
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_nonexistent_report_returns_404(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(reverse("moderation:moderator_report_detail", args=[999999])).status_code, 404)

    def test_view_is_read_only(self):
        self.client.force_login(self.moderator)
        self.client.get(self.url)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.PENDING)
        self.assertIsNone(self.report.reviewed_by)
        self.assertFalse(self.report.actions.exists())
        self.assertFalse(self.report.audit_events.exists())

    def test_post_not_allowed(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.post(self.url).status_code, 405)
