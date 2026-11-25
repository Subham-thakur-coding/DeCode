from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase
from django.urls import reverse

from moderation.models import ModerationAuditLog
from moderation.support_views import require_support_manager
from support.models import BugReport, ContactRequest


class SupportManagementTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.admin = User.objects.create_superuser(
            email="support-admin@example.invalid",
            password="QA-Only-Admin-Password-123!",
        )

        cls.user = User.objects.create_user(
            email="support-user@example.invalid",
            password="QA-Only-User-Password-123!",
        )

        cls.staff = User.objects.create_user(
            email="support-staff@example.invalid",
            password="QA-Only-Staff-Password-123!",
            is_staff=True,
        )

        cls.bug = BugReport.objects.create(
            reporter=cls.user,
            title="QA navigation issue",
            description="Synthetic navigation description",
            severity=BugReport.Severity.HIGH,
        )

        cls.other_bug = BugReport.objects.create(
            reporter=cls.user,
            title="QA layout issue",
            description="Synthetic layout description",
            severity=BugReport.Severity.LOW,
            status=BugReport.Status.RESOLVED,
        )

        cls.contact = ContactRequest.objects.create(
            user=cls.user,
            name="QA Sender",
            email="sender@example.invalid",
            subject="QA technical inquiry",
            category=ContactRequest.Category.TECHNICAL,
            message="Synthetic technical support message",
        )

        cls.other_contact = ContactRequest.objects.create(
            name="QA Guest",
            email="guest@example.invalid",
            subject="QA general inquiry",
            category=ContactRequest.Category.GENERAL,
            message="Synthetic guest support message",
            status=ContactRequest.Status.CLOSED,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def queue_url(self, kind):
        return reverse(
            "moderation:support_queue",
            kwargs={"kind": kind},
        )

    def detail_url(self, kind, record):
        return reverse(
            "moderation:support_detail",
            kwargs={
                "kind": kind,
                "record_id": record.pk,
            },
        )

    def update_data(self, status="IN_PROGRESS"):
        return {
            "status": status,
            "admin_notes": "QA private administrative note",
        }

    def test_dashboard_contains_support_navigation(self):
        response = self.client.get(
            reverse("moderation:moderator_dashboard")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.queue_url("bugs"))
        self.assertContains(response, self.queue_url("contacts"))

    def test_bug_queue_displays_existing_records(self):
        response = self.client.get(self.queue_url("bugs"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.bug.tracking_id)
        self.assertContains(response, self.other_bug.tracking_id)
        self.assertEqual(response.context["total"], 2)

    def test_contact_queue_displays_existing_records(self):
        response = self.client.get(self.queue_url("contacts"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.contact.subject)
        self.assertContains(response, self.other_contact.subject)
        self.assertEqual(response.context["total"], 2)

    def test_bug_detail_displays_description(self):
        response = self.client.get(
            self.detail_url("bugs", self.bug)
        )
        self.assertContains(response, self.bug.description)
        self.assertContains(response, self.bug.tracking_id)

    def test_contact_detail_displays_message(self):
        response = self.client.get(
            self.detail_url("contacts", self.contact)
        )
        self.assertContains(response, self.contact.message)
        self.assertContains(response, self.contact.email)

    def test_anonymous_access_denied(self):
        self.client.logout()

        for kind, record in (
            ("bugs", self.bug),
            ("contacts", self.contact),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.client.get(
                        self.queue_url(kind)
                    ).status_code,
                    302,
                )
                self.assertEqual(
                    self.client.get(
                        self.detail_url(kind, record)
                    ).status_code,
                    302,
                )

    def test_normal_user_access_denied(self):
        self.client.force_login(self.user)

        for kind, record in (
            ("bugs", self.bug),
            ("contacts", self.contact),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.client.get(
                        self.queue_url(kind)
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(
                        self.detail_url(kind, record)
                    ).status_code,
                    403,
                )

    def test_staff_without_superuser_access_denied(self):
        self.client.force_login(self.staff)

        for kind, record in (
            ("bugs", self.bug),
            ("contacts", self.contact),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.client.get(
                        self.queue_url(kind)
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(
                        self.detail_url(kind, record)
                    ).status_code,
                    403,
                )

    def test_inactive_superuser_permission_denied(self):
        self.admin.is_active = False

        with self.assertRaises(PermissionDenied):
            require_support_manager(self.admin)

    def test_superuser_without_staff_permission_denied(self):
        self.admin.is_staff = False

        with self.assertRaises(PermissionDenied):
            require_support_manager(self.admin)

    def test_unauthorized_post_does_not_modify_records(self):
        self.client.force_login(self.user)

        for kind, record in (
            ("bugs", self.bug),
            ("contacts", self.contact),
        ):
            with self.subTest(kind=kind):
                response = self.client.post(
                    self.detail_url(kind, record),
                    self.update_data(),
                )
                self.assertEqual(response.status_code, 403)

                record.refresh_from_db()
                self.assertEqual(record.status, "NEW")
                self.assertEqual(record.admin_notes, "")

        self.assertFalse(
            ModerationAuditLog.objects.filter(
                event_type__startswith="SUPPORT_"
            ).exists()
        )

    def test_bug_status_filter(self):
        response = self.client.get(
            self.queue_url("bugs"),
            {"status": "RESOLVED"},
        )
        self.assertContains(response, self.other_bug.tracking_id)
        self.assertNotContains(response, self.bug.tracking_id)

    def test_bug_severity_filter(self):
        response = self.client.get(
            self.queue_url("bugs"),
            {"category": "HIGH"},
        )
        self.assertContains(response, self.bug.tracking_id)
        self.assertNotContains(response, self.other_bug.tracking_id)

    def test_bug_tracking_id_search(self):
        response = self.client.get(
            self.queue_url("bugs"),
            {"q": self.bug.tracking_id},
        )
        self.assertContains(response, self.bug.title)
        self.assertNotContains(response, self.other_bug.title)

    def test_contact_status_filter(self):
        response = self.client.get(
            self.queue_url("contacts"),
            {"status": "CLOSED"},
        )
        self.assertContains(response, self.other_contact.subject)
        self.assertNotContains(response, self.contact.subject)

    def test_contact_category_filter(self):
        response = self.client.get(
            self.queue_url("contacts"),
            {"category": "TECHNICAL"},
        )
        self.assertContains(response, self.contact.subject)
        self.assertNotContains(response, self.other_contact.subject)

    def test_contact_email_search(self):
        response = self.client.get(
            self.queue_url("contacts"),
            {"q": self.contact.email},
        )
        self.assertContains(response, self.contact.subject)
        self.assertNotContains(response, self.other_contact.subject)

    def test_invalid_filters_are_safe(self):
        for kind in ("bugs", "contacts"):
            response = self.client.get(
                self.queue_url(kind),
                {
                    "status": "INVALID",
                    "category": "INVALID",
                },
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["status_filter"], "")
            self.assertEqual(response.context["category_filter"], "")

    def test_large_numeric_search_is_safe(self):
        for kind in ("bugs", "contacts"):
            response = self.client.get(
                self.queue_url(kind),
                {"q": "9" * 100},
            )
            self.assertEqual(response.status_code, 200)

    def test_bug_status_and_notes_update(self):
        response = self.client.post(
            self.detail_url("bugs", self.bug),
            self.update_data(),
        )
        self.assertEqual(response.status_code, 302)

        self.bug.refresh_from_db()

        self.assertEqual(self.bug.status, "IN_PROGRESS")
        self.assertEqual(
            self.bug.admin_notes,
            "QA private administrative note",
        )

        self.assertEqual(BugReport.objects.count(), 2)

    def test_contact_status_and_notes_update(self):
        response = self.client.post(
            self.detail_url("contacts", self.contact),
            self.update_data(),
        )
        self.assertEqual(response.status_code, 302)

        self.contact.refresh_from_db()

        self.assertEqual(self.contact.status, "IN_PROGRESS")
        self.assertEqual(
            self.contact.admin_notes,
            "QA private administrative note",
        )

        self.assertEqual(ContactRequest.objects.count(), 2)

    def test_bug_update_creates_audit_event(self):
        self.client.post(
            self.detail_url("bugs", self.bug),
            self.update_data(),
        )

        audit = ModerationAuditLog.objects.get(
            event_type="SUPPORT_BUG_UPDATED"
        )

        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertIsNone(audit.report_id)
        self.assertEqual(audit.details["support_id"], self.bug.pk)
        self.assertEqual(audit.details["previous_status"], "NEW")
        self.assertEqual(
            audit.details["new_status"],
            "IN_PROGRESS",
        )
        self.assertTrue(audit.details["admin_notes_changed"])
        self.assertNotIn(
            "QA private administrative note",
            str(audit.details),
        )

    def test_contact_update_creates_audit_event(self):
        self.client.post(
            self.detail_url("contacts", self.contact),
            self.update_data(),
        )

        audit = ModerationAuditLog.objects.get(
            event_type="SUPPORT_CONTACT_UPDATED"
        )

        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertEqual(
            audit.details["support_id"],
            self.contact.pk,
        )
        self.assertEqual(
            audit.details["support_type"],
            "contacts",
        )

    def test_invalid_status_is_rejected(self):
        response = self.client.post(
            self.detail_url("bugs", self.bug),
            self.update_data("INVALID"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

        self.bug.refresh_from_db()
        self.assertEqual(self.bug.status, "NEW")

    def test_oversized_notes_are_rejected(self):
        response = self.client.post(
            self.detail_url("contacts", self.contact),
            {
                "status": "IN_PROGRESS",
                "admin_notes": "x" * 10001,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

        self.contact.refresh_from_db()
        self.assertEqual(self.contact.status, "NEW")

    def test_no_change_does_not_create_audit_event(self):
        response = self.client.post(
            self.detail_url("bugs", self.bug),
            {
                "status": "NEW",
                "admin_notes": "",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            ModerationAuditLog.objects.filter(
                event_type="SUPPORT_BUG_UPDATED"
            ).exists()
        )

    def test_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        for kind, record in (
            ("bugs", self.bug),
            ("contacts", self.contact),
        ):
            response = client.post(
                self.detail_url(kind, record),
                self.update_data(),
            )
            self.assertEqual(response.status_code, 403)

            record.refresh_from_db()
            self.assertEqual(record.status, "NEW")

    def test_queue_rejects_post_requests(self):
        for kind in ("bugs", "contacts"):
            response = self.client.post(self.queue_url(kind))
            self.assertEqual(response.status_code, 405)

    def test_unknown_support_section_returns_404(self):
        response = self.client.get(
            self.queue_url("unknown")
        )
        self.assertEqual(response.status_code, 404)

    def test_missing_support_record_returns_404(self):
        response = self.client.get(
            reverse(
                "moderation:support_detail",
                kwargs={
                    "kind": "bugs",
                    "record_id": 999999,
                },
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_support_pages_are_not_cached(self):
        for url in (
            self.queue_url("bugs"),
            self.queue_url("contacts"),
            self.detail_url("bugs", self.bug),
            self.detail_url("contacts", self.contact),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIn(
                "no-store",
                response.headers.get("Cache-Control", ""),
            )

    def test_pagination(self):
        for index in range(21):
            ContactRequest.objects.create(
                name="QA Pagination",
                email="pagination@example.invalid",
                subject=f"QA pagination record {index}",
                message="Synthetic pagination test",
            )

        response = self.client.get(
            self.queue_url("contacts")
        )

        page = response.context["page_obj"]

        self.assertEqual(len(page.object_list), 20)
        self.assertTrue(page.has_next())

        response = self.client.get(
            self.queue_url("contacts"),
            {"page": 2},
        )

        self.assertEqual(
            len(response.context["page_obj"].object_list),
            3,
        )

    def test_audit_failure_rolls_back_status_and_notes(self):
        with patch(
            "moderation.support_views."
            "ModerationAuditLog.objects.create",
            side_effect=RuntimeError("Synthetic audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.detail_url("bugs", self.bug),
                    self.update_data(),
                )

        self.bug.refresh_from_db()

        self.assertEqual(self.bug.status, "NEW")
        self.assertEqual(self.bug.admin_notes, "")

    def test_guest_contact_detail_works(self):
        response = self.client.get(
            self.detail_url(
                "contacts",
                self.other_contact,
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "QA Guest")

    def test_bug_without_screenshot_displays_empty_state(self):
        response = self.client.get(
            self.detail_url("bugs", self.bug)
        )

        self.assertContains(
            response,
            "No screenshot attached.",
        )
