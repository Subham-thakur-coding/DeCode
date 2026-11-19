
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from community.models import CommunityPost, PostComment
from moderation.enforcement_services import hide_reported_comment
from moderation.models import (
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)
from moderation.services import submit_report


User = get_user_model()


class HideReportedCommentTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="hide-comment-reporter@example.com",
            password="TestPassword123!",
        )
        cls.moderator = User.objects.create_user(
            email="hide-comment-moderator@example.com",
            password="TestPassword123!",
        )
        cls.reviewer_only = User.objects.create_user(
            email="hide-comment-reviewer@example.com",
            password="TestPassword123!",
        )
        cls.other = User.objects.create_user(
            email="hide-comment-other@example.com",
            password="TestPassword123!",
        )
        cls.author = User.objects.create_user(
            email="hide-comment-author@example.com",
            password="TestPassword123!",
        )

        for codename in ("review_reports", "manage_moderation"):
            cls.moderator.user_permissions.add(
                Permission.objects.get(
                    codename=codename,
                    content_type__app_label="moderation",
                )
            )

        cls.reviewer_only.user_permissions.add(
            Permission.objects.get(
                codename="review_reports",
                content_type__app_label="moderation",
            )
        )

    def setUp(self):
        self.post = CommunityPost.objects.create(
            author=self.author,
            content="Community moderation discussion.",
        )

        self.comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Reported comment content.",
        )

        self.other_comment = PostComment.objects.create(
            post=self.post,
            author=self.other,
            content="Another visible comment.",
        )

        self.report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.COMMENT,
            target_id=self.comment.pk,
            reason=ModerationReport.Reason.SPAM,
            status=ModerationReport.Status.IN_REVIEW,
            reviewed_by=self.moderator,
        )

        self.url = reverse(
            "moderation:moderator_hide_comment",
            args=[self.report.pk],
        )

        self.detail_url = reverse(
            "community:detail",
            args=[self.post.pk],
        )

    def enforce(self, moderator=None, reason="Confirmed spam"):
        return hide_reported_comment(
            report_id=self.report.pk,
            moderator=moderator or self.moderator,
            reason=reason,
        )

    def test_success_hides_comment_and_records_action_and_audit(self):
        action = self.enforce()

        self.comment.refresh_from_db()
        self.report.refresh_from_db()

        self.assertEqual(
            self.comment.status,
            PostComment.Status.HIDDEN,
        )
        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )
        self.assertEqual(
            action.action_type,
            ModerationAction.ActionType.HIDE_COMMENT,
        )
        self.assertEqual(action.reason, "Confirmed spam")

        self.assertTrue(
            ModerationAuditLog.objects.filter(
                report=self.report,
                event_type="COMMENT_HIDDEN",
            ).exists()
        )

        self.assertTrue(
            PostComment.objects.filter(
                pk=self.comment.pk,
                content="Reported comment content.",
            ).exists()
        )

    def test_hidden_comment_disappears_from_public_detail(self):
        self.enforce()

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            self.comment,
            response.context["comments"],
        )
        self.assertIn(
            self.other_comment,
            response.context["comments"],
        )
        self.assertNotContains(
            response,
            "Reported comment content.",
        )
        self.assertContains(
            response,
            "Another visible comment.",
        )

    def test_hidden_comment_excluded_from_feed_count(self):
        self.enforce()

        response = self.client.get(
            reverse("community:feed")
        )

        self.assertEqual(response.status_code, 200)

        post = next(
            post
            for post in response.context["posts"]
            if post.pk == self.post.pk
        )

        self.assertEqual(post.comment_count, 1)

    def test_hidden_comment_cannot_be_deleted_by_author(self):
        self.enforce()

        self.client.force_login(self.author)

        response = self.client.post(
            reverse(
                "community:delete_comment",
                args=[self.post.pk, self.comment.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

        self.assertTrue(
            PostComment.objects.filter(
                pk=self.comment.pk,
                status=PostComment.Status.HIDDEN,
            ).exists()
        )

    def test_new_comment_count_excludes_hidden_comments(self):
        self.enforce()

        self.client.force_login(self.other)

        response = self.client.post(
            reverse(
                "community:create_comment",
                args=[self.post.pk],
            ),
            {"content": "New published comment."},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json()["comment_count"],
            2,
        )

    def test_deletion_count_excludes_hidden_comments(self):
        self.enforce()

        self.client.force_login(self.other)

        response = self.client.post(
            reverse(
                "community:delete_comment",
                args=[self.post.pk, self.other_comment.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["comment_count"],
            0,
        )

    def test_duplicate_hide_rejected_without_duplicate_records(self):
        self.enforce()

        with self.assertRaises(ValidationError):
            self.enforce()

        self.assertEqual(self.report.actions.count(), 1)
        self.assertEqual(self.report.audit_events.count(), 1)

    def test_no_manage_permission_denied(self):
        with self.assertRaises(PermissionDenied):
            self.enforce(moderator=self.reviewer_only)

        self.comment.refresh_from_db()

        self.assertEqual(
            self.comment.status,
            PostComment.Status.PUBLISHED,
        )

    def test_unassigned_moderator_denied(self):
        self.reviewer_only.user_permissions.add(
            Permission.objects.get(
                codename="manage_moderation",
                content_type__app_label="moderation",
            )
        )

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

    def test_resolved_report_rejected(self):
        self.report.status = ModerationReport.Status.RESOLVED
        self.report.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_non_comment_report_rejected(self):
        self.report.target_type = ModerationReport.TargetType.POST
        self.report.save(update_fields=["target_type"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_empty_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(reason="   ")

    def test_oversized_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self.enforce(reason="A" * 2001)

    def test_missing_target_rejected(self):
        self.report.target_id = self.comment.pk + 999999
        self.report.save(update_fields=["target_id"])

        with self.assertRaises(ValidationError):
            self.enforce()

    def test_anonymous_redirected(self):
        response = self.client.post(
            self.url,
            {"reason": "Spam"},
        )

        self.assertEqual(response.status_code, 302)

    def test_get_not_allowed(self):
        self.client.force_login(self.moderator)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 405)

    def test_post_succeeds_and_redirects(self):
        self.client.force_login(self.moderator)

        response = self.client.post(
            self.url,
            {"reason": "Spam"},
        )

        self.assertEqual(response.status_code, 302)

        self.comment.refresh_from_db()

        self.assertEqual(
            self.comment.status,
            PostComment.Status.HIDDEN,
        )

    def test_post_bad_reason_does_not_hide(self):
        self.client.force_login(self.moderator)

        response = self.client.post(
            self.url,
            {"reason": " "},
        )

        self.assertEqual(response.status_code, 400)

        self.comment.refresh_from_db()

        self.assertEqual(
            self.comment.status,
            PostComment.Status.PUBLISHED,
        )

    def test_regular_user_denied(self):
        self.client.force_login(self.other)

        response = self.client.post(
            self.url,
            {"reason": "Spam"},
        )

        self.assertEqual(response.status_code, 403)

    def test_report_detail_shows_hide_comment_button(self):
        self.client.force_login(self.moderator)

        response = self.client.get(
            reverse(
                "moderation:moderator_report_detail",
                args=[self.report.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Hide reported community comment",
        )

    def test_reviewer_without_manage_permission_cannot_see_button(self):
        self.report.reviewed_by = self.reviewer_only
        self.report.save(update_fields=["reviewed_by"])

        self.client.force_login(self.reviewer_only)

        response = self.client.get(
            reverse(
                "moderation:moderator_report_detail",
                args=[self.report.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Hide reported community comment",
        )

    def test_hidden_comment_cannot_be_reported_again(self):
        self.enforce()

        with self.assertRaises(ValidationError):
            submit_report(
                reporter=self.reporter,
                target_type=ModerationReport.TargetType.COMMENT,
                target_id=self.comment.pk,
                reason=ModerationReport.Reason.SPAM,
            )

    def test_hide_comment_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.moderator)

        response = client.post(
            self.url,
            {"reason": "Spam"},
        )

        self.assertEqual(response.status_code, 403)

        self.comment.refresh_from_db()
        self.assertEqual(
            self.comment.status,
            PostComment.Status.PUBLISHED,
        )
