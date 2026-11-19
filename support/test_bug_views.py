
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import BugReport


User = get_user_model()


class BugReportViewTests(TestCase):

    def setUp(self):
        cache.clear()

        self.user = User.objects.create_user(
            email="bugreport@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="TestPassword123!",
        )

        self.submit_url = reverse(
            "support:submit_bug_report"
        )
        self.list_url = reverse(
            "support:my_bug_reports"
        )

        self.valid_data = {
            "title": "Chat messages are not loading",
            "description": (
                "The chat page remains empty after "
                "opening an existing conversation."
            ),
            "steps_to_reproduce": (
                "Open Messages and select a conversation."
            ),
            "expected_behavior": (
                "The conversation messages should appear."
            ),
            "actual_behavior": (
                "The conversation remains empty."
            ),
            "severity": BugReport.Severity.MEDIUM,
        }

    def tearDown(self):
        cache.clear()

    def create_report(self, reporter=None):
        return BugReport.objects.create(
            reporter=reporter or self.user,
            title="Existing chat bug report",
            description=(
                "This is an existing bug report "
                "created for automated testing."
            ),
            severity=BugReport.Severity.HIGH,
        )

    # ======================================================
    # AUTHENTICATION
    # ======================================================

    def test_anonymous_cannot_open_submission_page(self):
        response = self.client.get(self.submit_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "next=",
            response["Location"],
        )

    def test_anonymous_cannot_submit_bug_report(self):
        response = self.client.post(
            self.submit_url,
            self.valid_data,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            BugReport.objects.count(),
            0,
        )

    def test_anonymous_cannot_view_report_list(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 302)

    def test_anonymous_cannot_view_report_detail(self):
        report = self.create_report()

        detail_url = reverse(
            "support:bug_report_detail",
            kwargs={"tracking_id": report.tracking_id},
        )

        response = self.client.get(detail_url)

        self.assertEqual(response.status_code, 302)

    # ======================================================
    # PAGE RENDERING
    # ======================================================

    def test_submission_page_loads(self):
        self.client.force_login(self.user)

        response = self.client.get(self.submit_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "support/bug_report_form.html",
        )

    def test_report_list_page_loads(self):
        self.client.force_login(self.user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "support/my_bug_reports.html",
        )

    def test_report_detail_page_loads(self):
        report = self.create_report()

        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": report.tracking_id,
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "support/bug_report_detail.html",
        )

    # ======================================================
    # SUBMISSION
    # ======================================================

    def test_valid_submission_creates_report(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.submit_url,
            self.valid_data,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            BugReport.objects.count(),
            1,
        )

        report = BugReport.objects.get()

        self.assertEqual(report.reporter, self.user)
        self.assertEqual(
            report.status,
            BugReport.Status.NEW,
        )
        self.assertTrue(
            report.tracking_id.startswith("BUG-")
        )

        self.assertRedirects(
            response,
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": report.tracking_id,
                },
            ),
        )

    def test_invalid_submission_not_saved(self):
        self.client.force_login(self.user)

        invalid_data = self.valid_data.copy()
        invalid_data["title"] = "Bug"
        invalid_data["description"] = "Short"

        response = self.client.post(
            self.submit_url,
            invalid_data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            BugReport.objects.count(),
            0,
        )

    def test_user_cannot_set_admin_controlled_fields(self):
        self.client.force_login(self.user)

        malicious_data = self.valid_data.copy()

        malicious_data.update({
            "status": BugReport.Status.RESOLVED,
            "admin_notes": "Approved by admin",
            "reporter": self.other_user.pk,
            "tracking_id": "BUG-FORGED",
        })

        response = self.client.post(
            self.submit_url,
            malicious_data,
        )

        self.assertEqual(response.status_code, 302)

        report = BugReport.objects.get()

        self.assertEqual(report.reporter, self.user)
        self.assertEqual(
            report.status,
            BugReport.Status.NEW,
        )
        self.assertEqual(report.admin_notes, "")
        self.assertNotEqual(
            report.tracking_id,
            "BUG-FORGED",
        )

    # ======================================================
    # OWNERSHIP
    # ======================================================

    def test_list_shows_only_own_reports(self):
        own_report = self.create_report(self.user)
        other_report = self.create_report(
            self.other_user
        )

        self.client.force_login(self.user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            own_report.tracking_id,
        )

        self.assertNotContains(
            response,
            other_report.tracking_id,
        )

    def test_user_cannot_view_other_users_report(self):
        report = self.create_report(self.other_user)

        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": report.tracking_id,
                },
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_unknown_tracking_id_returns_404(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": "BUG-UNKNOWN",
                },
            )
        )

        self.assertEqual(response.status_code, 404)

    # ======================================================
    # PRIVATE ADMIN DATA
    # ======================================================

    def test_admin_notes_not_exposed_in_detail(self):
        report = self.create_report()

        report.admin_notes = (
            "CONFIDENTIAL_INTERNAL_ADMIN_NOTE"
        )
        report.save()

        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": report.tracking_id,
                },
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            "CONFIDENTIAL_INTERNAL_ADMIN_NOTE",
        )

    # ======================================================
    # RATE LIMITING
    # ======================================================

    def test_rate_limit_blocks_sixth_submission(self):
        self.client.force_login(self.user)

        for _ in range(5):
            response = self.client.post(
                self.submit_url,
                self.valid_data,
            )
            self.assertEqual(
                response.status_code,
                302,
            )

        response = self.client.post(
            self.submit_url,
            self.valid_data,
        )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(
            BugReport.objects.count(),
            5,
        )

    def test_rate_limit_isolated_between_users(self):
        self.client.force_login(self.user)

        for _ in range(5):
            self.client.post(
                self.submit_url,
                self.valid_data,
            )

        self.client.force_login(self.other_user)

        response = self.client.post(
            self.submit_url,
            self.valid_data,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            BugReport.objects.count(),
            6,
        )

    # ======================================================
    # HTTP METHODS
    # ======================================================

    def test_submission_rejects_put(self):
        self.client.force_login(self.user)

        response = self.client.put(self.submit_url)

        self.assertEqual(response.status_code, 405)

    def test_report_list_rejects_post(self):
        self.client.force_login(self.user)

        response = self.client.post(self.list_url)

        self.assertEqual(response.status_code, 405)

    def test_report_detail_rejects_post(self):
        report = self.create_report()

        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "support:bug_report_detail",
                kwargs={
                    "tracking_id": report.tracking_id,
                },
            )
        )

        self.assertEqual(response.status_code, 405)
