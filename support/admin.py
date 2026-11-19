
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import BugReport, ContactRequest


# ==========================================================
# CONTACT REQUEST ADMIN
# ==========================================================


@admin.register(ContactRequest)
class ContactRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "subject",
        "name",
        "email",
        "category",
        "status_display",
        "created_at",
    )

    list_display_links = (
        "id",
        "subject",
    )

    list_filter = (
        "status",
        "category",
        "created_at",
    )

    search_fields = (
        "subject",
        "name",
        "email",
        "message",
    )

    readonly_fields = (
        "user",
        "name",
        "email",
        "subject",
        "category",
        "message",
        "created_at",
        "updated_at",
    )

    fields = (
        "user",
        "name",
        "email",
        "subject",
        "category",
        "message",
        "status",
        "admin_notes",
        "created_at",
        "updated_at",
    )

    ordering = ("-created_at",)
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    @admin.display(description="Status", ordering="status")
    def status_display(self, obj):
        colors = {
            ContactRequest.Status.NEW: "#22D3EE",
            ContactRequest.Status.IN_PROGRESS: "#A5B4FC",
            ContactRequest.Status.RESOLVED: "#34D399",
            ContactRequest.Status.CLOSED: "#94A3B8",
        }

        color = colors.get(obj.status, "#94A3B8")

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            color,
            obj.get_status_display(),
        )


# ==========================================================
# BUG REPORT ADMIN
# ==========================================================


@admin.register(BugReport)
class BugReportAdmin(admin.ModelAdmin):
    list_display = (
        "tracking_id",
        "title",
        "reporter",
        "severity_display",
        "status_display",
        "created_at",
    )

    list_display_links = (
        "tracking_id",
        "title",
    )

    list_filter = (
        "severity",
        "status",
        "created_at",
    )

    search_fields = (
        "tracking_id",
        "title",
        "description",
        "reporter__email",
    )

    readonly_fields = (
        "tracking_id",
        "reporter",
        "title",
        "description",
        "steps_to_reproduce",
        "expected_behavior",
        "actual_behavior",
        "severity",
        "screenshot_download",
        "created_at",
        "updated_at",
    )

    fields = (
        "tracking_id",
        "reporter",
        "title",
        "description",
        "steps_to_reproduce",
        "expected_behavior",
        "actual_behavior",
        "severity",
        "screenshot_download",
        "status",
        "admin_notes",
        "created_at",
        "updated_at",
    )

    ordering = ("-created_at",)
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    @admin.display(description="Screenshot")
    def screenshot_download(self, obj):
        """
        Display a secure screenshot download link.

        Screenshots are stored privately and do not
        have public media URLs.

        The download view independently checks whether
        the requesting user owns the report or is an
        authorized administrator.
        """

        if not obj or not obj.pk:
            return "Not available"

        if not obj.screenshot:
            return "No screenshot attached"

        screenshot_url = reverse(
            "support:bug_report_screenshot",
            kwargs={
                "tracking_id": obj.tracking_id,
            },
        )

        return format_html(
            '<a href="{}" target="_blank" '
            'rel="noopener noreferrer">'
            'Download screenshot</a>',
            screenshot_url,
        )

    @admin.display(
        description="Severity",
        ordering="severity",
    )
    def severity_display(self, obj):
        colors = {
            BugReport.Severity.LOW: "#94A3B8",
            BugReport.Severity.MEDIUM: "#22D3EE",
            BugReport.Severity.HIGH: "#FBBF24",
            BugReport.Severity.CRITICAL: "#FB7185",
        }

        color = colors.get(obj.severity, "#94A3B8")

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            color,
            obj.get_severity_display(),
        )

    @admin.display(
        description="Status",
        ordering="status",
    )
    def status_display(self, obj):
        colors = {
            BugReport.Status.NEW: "#22D3EE",
            BugReport.Status.UNDER_REVIEW: "#A5B4FC",
            BugReport.Status.IN_PROGRESS: "#FBBF24",
            BugReport.Status.RESOLVED: "#34D399",
            BugReport.Status.CLOSED: "#94A3B8",
        }

        color = colors.get(obj.status, "#94A3B8")

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            color,
            obj.get_status_display(),
        )
