"""Secure report lifecycle operations. No content sanctions are applied here."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from moderation.models import ModerationAuditLog, ModerationReport
from moderation.permissions import require_review_report


@transaction.atomic
def transition_report(*, report_id, moderator, action, resolution_note=""):
    """Transition a report and write an audit event in the same transaction."""
    report = ModerationReport.objects.select_for_update().get(pk=report_id)
    require_review_report(moderator, report)

    if action == "start":
        if report.status != ModerationReport.Status.PENDING:
            raise ValidationError("Only pending reports can be started.")
        report.status = ModerationReport.Status.IN_REVIEW
        report.reviewed_by = moderator
        report.reviewed_at = timezone.now()
        report.resolution_note = ""
        event_type = "REPORT_REVIEW_STARTED"
    elif action in {"resolve", "dismiss"}:
        if report.status != ModerationReport.Status.IN_REVIEW:
            raise ValidationError("Only reports in review can be completed.")
        if report.reviewed_by_id != moderator.pk:
            raise PermissionDenied("Only the assigned reviewer can complete this report.")
        if not isinstance(resolution_note, str):
            raise ValidationError("A valid resolution note is required.")
        note = resolution_note.strip()
        if not note or len(note) > 2000:
            raise ValidationError("A resolution note of 1–2000 characters is required.")
        report.status = (
            ModerationReport.Status.RESOLVED
            if action == "resolve" else ModerationReport.Status.DISMISSED
        )
        report.resolution_note = note
        report.reviewed_at = timezone.now()
        event_type = "REPORT_RESOLVED" if action == "resolve" else "REPORT_DISMISSED"
    else:
        raise ValidationError("Unknown review action.")

    report.full_clean()
    report.save(update_fields=["status", "reviewed_by", "reviewed_at", "resolution_note", "updated_at"])
    ModerationAuditLog.objects.create(
        actor=moderator,
        report=report,
        event_type=event_type,
        details={
            "status": report.status,
            "reviewer_id": moderator.pk,
            "resolution_note": report.resolution_note if action != "start" else "",
        },
    )
    return report
