
from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):

    class Type(models.TextChoices):
        CONNECTION_REQUEST = (
            "connection_request",
            "Connection request",
        )
        CONNECTION_ACCEPTED = (
            "connection_accepted",
            "Connection accepted",
        )
        PROJECT_APPLICATION = (
            "project_application",
            "Project application",
        )
        APPLICATION_ACCEPTED = (
            "application_accepted",
            "Application accepted",
        )
        APPLICATION_REJECTED = (
            "application_rejected",
            "Application rejected",
        )
        GROUP_INVITATION = (
            "group_invitation",
            "Group invitation",
        )
        DIRECT_MESSAGE = (
            "direct_message",
            "Direct message",
        )
        WORKSPACE_ACTIVITY = (
            "workspace_activity",
            "Workspace activity",
        )
        GITHUB_ACTIVITY = (
            "github_activity",
            "GitHub activity",
        )
        SYSTEM = (
            "system",
            "System",
        )

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="triggered_notifications",
        null=True,
        blank=True,
    )

    notification_type = models.CharField(
        max_length=40,
        choices=Type.choices,
    )

    title = models.CharField(
        max_length=180,
    )

    message = models.TextField(
        max_length=1000,
        blank=True,
    )

    target_url = models.CharField(
        max_length=500,
        blank=True,
    )

    event_key = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        help_text=(
            "Optional unique event identifier "
            "for preventing duplicate notifications."
        ),
    )

    is_read = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    read_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = [
            "-created_at",
            "-id",
        ]

        indexes = [
            models.Index(
                fields=[
                    "recipient",
                    "is_read",
                    "-created_at",
                ],
                name="notif_rec_read_created_idx",
            ),
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "recipient",
                    "event_key",
                ],
                name="uniq_notif_recipient_event",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_notification_type_display()} "
            f"for user {self.recipient_id}"
        )

    def mark_as_read(self):
        if self.is_read:
            return False

        now = timezone.now()

        updated = type(self).objects.filter(
            pk=self.pk,
            is_read=False,
        ).update(
            is_read=True,
            read_at=now,
        )

        if updated:
            self.is_read = True
            self.read_at = now

        return bool(updated)
