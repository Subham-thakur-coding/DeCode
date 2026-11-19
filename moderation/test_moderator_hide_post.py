from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from community.models import CommunityPost
from moderation.enforcement_services import hide_reported_post
from moderation.models import ModerationAction, ModerationAuditLog, ModerationReport

User = get_user_model()


class HideReportedPostTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(email="hide-reporter@example.com", password="TestPassword123!")
        cls.moderator = User.objects.create_user(email="hide-moderator@example.com", password="TestPassword123!")
        cls.reviewer_only = User.objects.create_user(email="hide-reviewer@example.com", password="TestPassword123!")
        cls.other = User.objects.create_user(email="hide-other@example.com", password="TestPassword123!")
        cls.author = User.objects.create_user(email="hide-author@example.com", password="TestPassword123!")
        for codename in ("review_reports", "manage_moderation"):
            cls.moderator.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label="moderation"))
        cls.reviewer_only.user_permissions.add(Permission.objects.get(codename="review_reports", content_type__app_label="moderation"))

    def setUp(self):
        self.post = CommunityPost.objects.create(author=self.author, content="Reported post")
        self.report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=self.post.pk,
            reason=ModerationReport.Reason.SPAM,
            status=ModerationReport.Status.IN_REVIEW,
            reviewed_by=self.moderator,
        )
        self.url = reverse("moderation:moderator_hide_post", args=[self.report.pk])

    def enforce(self, moderator=None, reason="Confirmed spam"):
        return hide_reported_post(report_id=self.report.pk, moderator=moderator or self.moderator, reason=reason)

    def test_success_hides_post_and_records_action_and_audit(self):
        action = self.enforce()
        self.post.refresh_from_db()
        self.report.refresh_from_db()
        self.assertEqual(self.post.status, CommunityPost.Status.HIDDEN)
        self.assertEqual(self.report.status, ModerationReport.Status.IN_REVIEW)
        self.assertEqual(action.action_type, ModerationAction.ActionType.HIDE_POST)
        self.assertEqual(action.reason, "Confirmed spam")
        self.assertTrue(ModerationAuditLog.objects.filter(report=self.report, event_type="POST_HIDDEN").exists())

    def test_hidden_post_disappears_from_public_detail(self):
        self.enforce()
        self.assertEqual(self.client.get(reverse("community:detail", args=[self.post.pk])).status_code, 404)

    def test_duplicate_hide_rejected_without_duplicate_records(self):
        self.enforce()
        with self.assertRaises(ValidationError):
            self.enforce()
        self.assertEqual(self.report.actions.count(), 1)
        self.assertEqual(self.report.audit_events.count(), 1)

    def test_no_manage_permission_denied(self):
        with self.assertRaises(PermissionDenied):
            self.enforce(moderator=self.reviewer_only)
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, CommunityPost.Status.PUBLISHED)

    def test_unassigned_moderator_denied(self):
        self.reviewer_only.user_permissions.add(Permission.objects.get(codename="manage_moderation", content_type__app_label="moderation"))
        with self.assertRaises(PermissionDenied):
            self.enforce(moderator=self.reviewer_only)

    def test_self_review_denied(self):
        self.report.reporter = self.moderator
        self.report.save(update_fields=["reporter"])
        with self.assertRaises(PermissionDenied):
            self.enforce()

    def test_pending_report_rejected(self):
        self.report.status = ModerationReport.Status.PENDING
        self.report.save(update_fields=["status"])
        with self.assertRaises(ValidationError):
            self.enforce()

    def test_non_post_report_rejected(self):
        self.report.target_type = ModerationReport.TargetType.MESSAGE
        self.report.save(update_fields=["target_type"])
        with self.assertRaises(ValidationError):
            self.enforce()

    def test_empty_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(reason="  ")

    def test_missing_target_rejected(self):
        self.report.target_id = self.post.pk + 999999
        self.report.save(update_fields=["target_id"])
        with self.assertRaises(ValidationError):
            self.enforce()

    def test_anonymous_redirected(self):
        self.assertEqual(self.client.post(self.url, {"reason": "Spam"}).status_code, 302)

    def test_get_not_allowed(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_post_succeeds_and_redirects(self):
        self.client.force_login(self.moderator)
        response = self.client.post(self.url, {"reason": "Spam"})
        self.assertEqual(response.status_code, 302)
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, CommunityPost.Status.HIDDEN)

    def test_post_bad_reason_does_not_hide(self):
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.post(self.url, {"reason": " "}).status_code, 400)
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, CommunityPost.Status.PUBLISHED)

    def test_regular_user_denied(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url, {"reason": "Spam"}).status_code, 403)

    def test_report_detail_shows_hide_button_to_assigned_manager(self):
        self.client.force_login(self.moderator)
        response = self.client.get(reverse("moderation:moderator_report_detail", args=[self.report.pk]))
        self.assertContains(response, "Hide reported community post")
