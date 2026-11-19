from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from moderation.models import ModerationAuditLog, ModerationReport

User = get_user_model()


class ModeratorReviewActionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(email="review-reporter@example.com", password="TestPassword123!")
        cls.moderator = User.objects.create_user(email="review-moderator@example.com", password="TestPassword123!")
        cls.other_moderator = User.objects.create_user(email="review-second@example.com", password="TestPassword123!")
        cls.developer = User.objects.create_user(email="review-developer@example.com", password="TestPassword123!")
        permission = Permission.objects.get(codename="review_reports", content_type__app_label="moderation")
        cls.moderator.user_permissions.add(permission)
        cls.other_moderator.user_permissions.add(permission)
        cls.reporter.user_permissions.add(permission)

    def setUp(self):
        self.report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=123,
            reason=ModerationReport.Reason.SPAM,
        )

    def url(self, action):
        return reverse("moderation:moderator_report_action", args=[self.report.pk, action])

    def test_anonymous_cannot_start(self):
        self.assertEqual(self.client.post(self.url("start")).status_code, 302)

    def test_regular_user_denied(self):
        self.client.force_login(self.developer)
        self.assertEqual(self.client.post(self.url("start")).status_code, 403)

    def test_reporter_cannot_start_own_report(self):
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.post(self.url("start")).status_code, 403)

    def test_get_cannot_change_status(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(self.url("start")).status_code, 405)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.PENDING)

    def test_start_assigns_and_audits(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.post(self.url("start")).status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.IN_REVIEW)
        self.assertEqual(self.report.reviewed_by_id, self.moderator.pk)
        self.assertIsNotNone(self.report.reviewed_at)
        self.assertEqual(self.report.audit_events.get().event_type, "REPORT_REVIEW_STARTED")

    def test_duplicate_start_rejected_without_duplicate_audit(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.assertEqual(self.client.post(self.url("start")).status_code, 400)
        self.assertEqual(self.report.audit_events.count(), 1)

    def test_resolve_requires_note(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.assertEqual(self.client.post(self.url("resolve"), {"resolution_note": " "}).status_code, 400)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.IN_REVIEW)
        self.assertEqual(self.report.audit_events.count(), 1)

    def test_assigned_moderator_can_resolve(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.assertEqual(self.client.post(self.url("resolve"), {"resolution_note": "Reviewed evidence."}).status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.RESOLVED)
        self.assertEqual(self.report.resolution_note, "Reviewed evidence.")
        self.assertEqual(list(self.report.audit_events.values_list("event_type", flat=True)), ["REPORT_RESOLVED", "REPORT_REVIEW_STARTED"])
        self.assertFalse(self.report.actions.exists())

    def test_assigned_moderator_can_dismiss(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.assertEqual(self.client.post(self.url("dismiss"), {"resolution_note": "Insufficient evidence."}).status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.DISMISSED)
        self.assertEqual(self.report.audit_events.count(), 2)

    def test_other_moderator_cannot_complete(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.client.force_login(self.other_moderator)
        self.assertEqual(self.client.post(self.url("resolve"), {"resolution_note": "No."}).status_code, 403)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, ModerationReport.Status.IN_REVIEW)

    def test_closed_report_cannot_be_reopened(self):
        self.client.force_login(self.moderator)
        self.client.post(self.url("start"))
        self.client.post(self.url("dismiss"), {"resolution_note": "No violation."})
        self.assertEqual(self.client.post(self.url("start")).status_code, 400)
        self.assertEqual(self.client.post(self.url("resolve"), {"resolution_note": "Changed mind."}).status_code, 400)
        self.assertEqual(self.report.audit_events.count(), 2)

    def test_invalid_action_not_found(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.post(self.url("invalid")).status_code, 404)

    def test_missing_report_not_found(self):
        self.client.force_login(self.moderator)
        url = reverse("moderation:moderator_report_action", args=[999999, "start"])
        self.assertEqual(self.client.post(url).status_code, 404)
