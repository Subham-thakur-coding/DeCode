
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from community.models import CommunityPost
from moderation.models import ModerationReport


User = get_user_model()


class ModerationReportingViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="reporter-view@example.com",
            password="TestPassword123!",
        )

        cls.author = User.objects.create_user(
            email="author-view@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="other-view@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="A community post for reporting tests.",
            status=CommunityPost.Status.PUBLISHED,
        )

    def setUp(self):
        self.client.force_login(self.reporter)

    def report_url(self, target_type="POST", target_id=None):
        return reverse(
            "moderation:submit_report",
            kwargs={
                "target_type": target_type,
                "target_id": target_id or self.post.pk,
            },
        )

    def test_authenticated_user_can_open_report_form(self):
        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "moderation/report_form.html",
        )
        self.assertContains(response, "Submit a report")

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()

        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 302)

    def test_valid_post_report_creates_report(self):
        response = self.client.post(
            self.report_url(),
            {
                "reason": ModerationReport.Reason.SPAM,
                "description": "Repeated unsolicited content.",
            },
        )

        self.assertEqual(ModerationReport.objects.count(), 1)

        report = ModerationReport.objects.get()

        self.assertEqual(report.reporter, self.reporter)
        self.assertEqual(
            report.target_type,
            ModerationReport.TargetType.POST,
        )
        self.assertEqual(report.target_id, self.post.pk)
        self.assertEqual(
            report.reason,
            ModerationReport.Reason.SPAM,
        )
        self.assertEqual(
            report.status,
            ModerationReport.Status.PENDING,
        )

        self.assertRedirects(
            response,
            reverse(
                "moderation:report_success",
                kwargs={"report_id": report.pk},
            ),
            fetch_redirect_response=False,
        )

    def test_invalid_reason_does_not_create_report(self):
        response = self.client.post(
            self.report_url(),
            {
                "reason": "INVALID_REASON",
                "description": "Invalid submission.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ModerationReport.objects.count(), 0)
        self.assertContains(response, "Select a valid choice")

    def test_missing_reason_does_not_create_report(self):
        response = self.client.post(
            self.report_url(),
            {
                "reason": "",
                "description": "Missing reason.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ModerationReport.objects.count(), 0)

    def test_description_over_limit_is_rejected(self):
        response = self.client.post(
            self.report_url(),
            {
                "reason": ModerationReport.Reason.SPAM,
                "description": "A" * 2001,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ModerationReport.objects.count(), 0)

    def test_nonexistent_target_returns_404(self):
        response = self.client.get(
            self.report_url(target_id=999999)
        )

        self.assertEqual(response.status_code, 404)

    def test_unsupported_target_type_returns_404(self):
        response = self.client.get(
            self.report_url(target_type="UNKNOWN")
        )

        self.assertEqual(response.status_code, 404)

    def test_hidden_post_cannot_be_reported(self):
        self.post.status = CommunityPost.Status.HIDDEN
        self.post.save(update_fields=["status"])

        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 404)

    def test_inactive_account_cannot_submit_report(self):
        self.reporter.is_active = False
        self.reporter.save(update_fields=["is_active"])

        response = self.client.post(
            self.report_url(),
            {
                "reason": ModerationReport.Reason.SPAM,
                "description": "Test.",
            },
        )

        self.assertNotEqual(response.status_code, 200)
        self.assertEqual(ModerationReport.objects.count(), 0)

    def test_success_page_is_accessible_to_reporter(self):
        report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=self.post.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        response = self.client.get(
            reverse(
                "moderation:report_success",
                kwargs={"report_id": report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "moderation/report_success.html",
        )

    def test_other_user_cannot_view_report_confirmation(self):
        report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=self.post.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        self.client.force_login(self.other_user)

        response = self.client.get(
            reverse(
                "moderation:report_success",
                kwargs={"report_id": report.pk},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_anonymous_user_cannot_view_confirmation(self):
        report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.POST,
            target_id=self.post.pk,
            reason=ModerationReport.Reason.SPAM,
        )

        self.client.logout()

        response = self.client.get(
            reverse(
                "moderation:report_success",
                kwargs={"report_id": report.pk},
            )
        )

        self.assertEqual(response.status_code, 302)

    def test_get_request_does_not_create_report(self):
        response = self.client.get(self.report_url())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ModerationReport.objects.count(), 0)

    def test_csrf_protection_blocks_untrusted_post(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.reporter)

        response = csrf_client.post(
            self.report_url(),
            {
                "reason": ModerationReport.Reason.SPAM,
                "description": "CSRF test.",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(ModerationReport.objects.count(), 0)

    def test_reporter_cannot_be_overridden_by_post_data(self):
        response = self.client.post(
            self.report_url(),
            {
                "reason": ModerationReport.Reason.SPAM,
                "description": "Reporter override attempt.",
                "reporter": self.other_user.pk,
                "target_type": "USER",
                "target_id": self.other_user.pk,
            },
        )

        self.assertEqual(response.status_code, 302)

        report = ModerationReport.objects.get()

        self.assertEqual(report.reporter, self.reporter)
        self.assertEqual(
            report.target_type,
            ModerationReport.TargetType.POST,
        )
        self.assertEqual(report.target_id, self.post.pk)
