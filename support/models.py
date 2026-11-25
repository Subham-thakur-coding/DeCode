
import uuid

from django.conf import settings
from django.db import models

from .storage import PrivateBugScreenshotStorage

# ==========================================================
# CONTACT REQUESTS
# ==========================================================


class ContactRequest(models.Model):
    class Category(models.TextChoices):
        GENERAL = "GENERAL", "General Inquiry"
        ACCOUNT = "ACCOUNT", "Account Support"
        TECHNICAL = "TECHNICAL", "Technical Support"
        FEEDBACK = "FEEDBACK", "Feedback"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contact_requests",
    )

    name = models.CharField(max_length=120)
    email = models.EmailField(max_length=254)
    subject = models.CharField(max_length=200)

    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.GENERAL,
    )

    message = models.TextField(max_length=5000)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )

    admin_notes = models.TextField(
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Contact Request"
        verbose_name_plural = "Contact Requests"
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="support_contact_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.subject} ({self.email})"


# ==========================================================
# BUG REPORTS
# ==========================================================


def generate_bug_tracking_id():
    """
    Generate a random public tracking identifier.

    Database uniqueness is enforced separately.
    """
    return f"BUG-{uuid.uuid4().hex[:16].upper()}"


def bug_screenshot_upload_path(instance, filename):
    """
    Generate a server-controlled filename instead of
    trusting the original uploaded filename.
    """
    extension = filename.rsplit(".", 1)[-1].lower()

    return (
        f"bug_reports/{instance.tracking_id}/"
        f"{uuid.uuid4().hex}.{extension}"
    )


from security.querysets import ProtectedUploadManager


class BugReport(models.Model):

    objects = ProtectedUploadManager()

    class Severity(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        CRITICAL = "CRITICAL", "Critical"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    tracking_id = models.CharField(
        max_length=20,
        unique=True,
        default=generate_bug_tracking_id,
        editable=False,
    )

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_bug_reports",
    )

    title = models.CharField(
        max_length=200,
    )

    description = models.TextField(
        max_length=5000,
    )

    steps_to_reproduce = models.TextField(
        max_length=5000,
        blank=True,
        default="",
    )

    expected_behavior = models.TextField(
        max_length=3000,
        blank=True,
        default="",
    )

    actual_behavior = models.TextField(
        max_length=3000,
        blank=True,
        default="",
    )

    severity = models.CharField(
        max_length=20,
        choices=Severity.choices,
        default=Severity.MEDIUM,
        db_index=True,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )

    screenshot = models.ImageField(
        upload_to=bug_screenshot_upload_path,
        storage=PrivateBugScreenshotStorage(),
        blank=True,
        null=True,
    )

    admin_notes = models.TextField(
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"
        ordering = ["-created_at"]

        verbose_name = "Bug Report"
        verbose_name_plural = "Bug Reports"

        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="support_bug_status_idx",
            ),
            models.Index(
                fields=["severity", "created_at"],
                name="support_bug_severity_idx",
            ),
        ]

    def __str__(self):
        return f"{self.tracking_id} - {self.title}"
