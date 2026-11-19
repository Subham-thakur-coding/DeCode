from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from moderation.models import ModerationReport

User = get_user_model()


class ModeratorDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="queue-reporter@example.com", password="TestPassword123!"
        )
        cls.moderator = User.objects.create_user(
            email="queue-moderator@example.com", password="TestPassword123!"
        )
        cls.staff_without_permission = User.objects.create_user(
            email="queue-staff@example.com", password="TestPassword123!"
        )
        cls.staff_without_permission.is_staff = True
        cls.staff_without_permission.save(update_fields=["is_staff"])
        cls.moderator.user_permissions.add(
            Permission.objects.get(
                codename="review_reports", content_type__app_label="moderation"
            )
        )
        cls.report = ModerationReport.objects.create(
            reporter=cls.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=1,
            reason=ModerationReport.Reason.SPAM,
            description="Unsolicited links",
            evidence_snapshot='{"content":"private evidence"}',
        )

    def setUp(self):
        self.url = reverse("moderation:moderator_dashboard")

    def test_anonymous_user_redirected(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_regular_user_denied(self):
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_staff_without_permission_denied(self):
        self.client.force_login(self.staff_without_permission)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_moderator_can_view_queue(self):
        self.client.force_login(self.moderator)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "moderation/moderator_dashboard.html")
        self.assertContains(response, "Report queue")
        self.assertContains(response, "#1")

    def test_search_and_status_filters(self):
        self.client.force_login(self.moderator)
        response = self.client.get(self.url, {"status": "PENDING", "q": "Unsolicited"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        response = self.client.get(self.url, {"status": "RESOLVED"})
        self.assertEqual(response.context["page_obj"].paginator.count, 0)

    def test_queue_does_not_expose_evidence(self):
        self.client.force_login(self.moderator)
        response = self.client.get(self.url)
        self.assertNotContains(response, "private evidence")

    def test_get_does_not_modify_report(self):
        self.client.force_login(self.moderator)
        self.client.get(self.url)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.PENDING)
        self.assertIsNone(self.report.reviewed_by)
