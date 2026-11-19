
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from moderation.models import (
    AccountRestriction,
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)


User = get_user_model()


class AccountRestrictionHTTPTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="http-reporter@example.com",
            password="TestPassword123!",
        )
        cls.target = User.objects.create_user(
            email="http-target@example.com",
            password="TestPassword123!",
        )
        cls.moderator = User.objects.create_user(
            email="http-moderator@example.com",
            password="TestPassword123!",
        )
        cls.other_moderator = User.objects.create_user(
            email="http-other-moderator@example.com",
            password="TestPassword123!",
        )
        cls.regular_user = User.objects.create_user(
            email="http-regular@example.com",
            password="TestPassword123!",
        )

        for moderator in (cls.moderator, cls.other_moderator):
            for codename in ("review_reports", "manage_moderation"):
                moderator.user_permissions.add(
                    Permission.objects.get(
                        codename=codename,
                        content_type__app_label="moderation",
                    )
                )

    def setUp(self):
        self.report = ModerationReport.objects.create(
            reporter=self.reporter,
            target_type=ModerationReport.TargetType.USER,
            target_id=self.target.pk,
            reason=ModerationReport.Reason.SPAM,
            status=ModerationReport.Status.IN_REVIEW,
            reviewed_by=self.moderator,
        )

        self.url = reverse(
            "moderation:moderator_restrict_account",
            kwargs={"report_id": self.report.pk},
        )

        self.detail_url = reverse(
            "moderation:moderator_report_detail",
            kwargs={"report_id": self.report.pk},
        )

        self.payload = {
            "restriction_type": (
                AccountRestriction.RestrictionType.COMMUNITY
            ),
            "reason": "Repeated community spam",
            "expires_at": "",
        }

    def test_authorized_post_creates_restriction(self):
        self.client.force_login(self.moderator)

        response = self.client.post(self.url, self.payload)

        self.assertRedirects(response, self.detail_url)

        restriction = AccountRestriction.objects.get(
            user=self.target,
        )

        self.assertEqual(
            restriction.restriction_type,
            AccountRestriction.RestrictionType.COMMUNITY,
        )

        self.assertEqual(
            ModerationAction.objects.filter(
                report=self.report,
                action_type=(
                    ModerationAction.ActionType.RESTRICT_ACCOUNT
                ),
            ).count(),
            1,
        )

        self.assertEqual(
            ModerationAuditLog.objects.filter(
                report=self.report,
                event_type="ACCOUNT_RESTRICTED",
            ).count(),
            1,
        )

        self.report.refresh_from_db()

        self.assertEqual(
            self.report.status,
            ModerationReport.Status.IN_REVIEW,
        )

    def test_get_is_not_allowed(self):
        self.client.force_login(self.moderator)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 405)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_anonymous_user_redirected(self):
        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 302)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_regular_user_forbidden(self):
        self.client.force_login(self.regular_user)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_unassigned_moderator_forbidden(self):
        self.client.force_login(self.other_moderator)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_pending_report_rejected(self):
        self.report.status = ModerationReport.Status.PENDING
        self.report.save(update_fields=["status"])

        self.client.force_login(self.moderator)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_resolved_report_rejected(self):
        self.report.status = ModerationReport.Status.RESOLVED
        self.report.save(update_fields=["status"])

        self.client.force_login(self.moderator)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_invalid_restriction_type_rejected(self):
        self.client.force_login(self.moderator)

        payload = {
            **self.payload,
            "restriction_type": "INVALID",
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_empty_reason_rejected(self):
        self.client.force_login(self.moderator)

        payload = {
            **self.payload,
            "reason": "   ",
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_invalid_expiration_rejected(self):
        self.client.force_login(self.moderator)

        payload = {
            **self.payload,
            "expires_at": "not-a-date",
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_past_expiration_rejected(self):
        self.client.force_login(self.moderator)

        past = (
            timezone.now() - timedelta(days=1)
        ).strftime("%Y-%m-%dT%H:%M")

        payload = {
            **self.payload,
            "expires_at": past,
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountRestriction.objects.exists())

    def test_future_expiration_accepted(self):
        self.client.force_login(self.moderator)

        future = (
            timezone.now() + timedelta(days=7)
        ).strftime("%Y-%m-%dT%H:%M")

        payload = {
            **self.payload,
            "expires_at": future,
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 302)

        restriction = AccountRestriction.objects.get(
            user=self.target,
        )

        self.assertIsNotNone(restriction.expires_at)
        self.assertTrue(restriction.is_currently_active)

    def test_duplicate_restriction_rejected(self):
        self.client.force_login(self.moderator)

        first = self.client.post(self.url, self.payload)
        second = self.client.post(self.url, self.payload)

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 400)

        self.assertEqual(
            AccountRestriction.objects.filter(
                user=self.target,
            ).count(),
            1,
        )

    def test_missing_report_returns_404(self):
        self.client.force_login(self.moderator)

        missing_url = reverse(
            "moderation:moderator_restrict_account",
            kwargs={"report_id": 999999},
        )

        response = self.client.post(
            missing_url,
            self.payload,
        )

        self.assertEqual(response.status_code, 404)

    def test_restriction_form_visible_to_assigned_moderator(self):
        self.client.force_login(self.moderator)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Restrict developer account",
        )
        self.assertContains(
            response,
            self.url,
        )

    def test_restriction_form_hidden_for_pending_report(self):
        self.report.status = ModerationReport.Status.PENDING
        self.report.save(update_fields=["status"])

        self.client.force_login(self.moderator)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "Apply account restriction",
        )

    def test_csrf_protection(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.moderator)

        response = csrf_client.post(
            self.url,
            self.payload,
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(AccountRestriction.objects.exists())
