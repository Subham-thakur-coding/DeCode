"""Persistent notifications for blocked unsafe uploads."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from moderation.models import ModerationReport
from notifications.models import Notification
from notifications.services import create_notification


SECURITY_WARNING_TITLE = (
    "Security warning - Upload blocked"
)

SECURITY_WARNING_MESSAGE = (
    "Your recent file upload was blocked because "
    "potentially unsafe content was detected. "
    "A security incident has been recorded for review. "
    "Please select a different file."
)


@transaction.atomic
def notify_upload_incident(*, report):
    """Notify only the uploader associated with a saved incident."""

    if (
        not isinstance(report, ModerationReport)
        or report.pk is None
    ):
        raise ValidationError(
            "A saved security incident is required."
        )

    stored_report = (
        ModerationReport.objects
        .filter(pk=report.pk)
        .first()
    )

    if stored_report is None:
        raise ValidationError(
            "Security incident does not exist."
        )

    if (
        stored_report.origin
        != ModerationReport.Origin.SYSTEM
        or stored_report.reason
        != ModerationReport.Reason.MALWARE
        or stored_report.target_type
        != ModerationReport.TargetType.USER
        or stored_report.reporter_id is not None
    ):
        raise ValidationError(
            "Invalid security incident."
        )

    User = get_user_model()

    recipient = (
        User.objects
        .filter(
            pk=stored_report.target_id,
            is_active=True,
        )
        .first()
    )

    if recipient is None:
        raise ValidationError(
            "Incident recipient is unavailable."
        )

    notification, created = create_notification(
        recipient=recipient,
        notification_type=Notification.Type.SYSTEM,
        title=SECURITY_WARNING_TITLE,
        message=SECURITY_WARNING_MESSAGE,
        actor=None,
        target_url="",
        event_key=(
            f"security:upload-incident:{stored_report.pk}"
        ),
    )

    return notification, created
