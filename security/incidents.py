"""Record verified upload security incidents."""

import json
from enum import StrEnum

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from moderation.models import (
    ModerationAuditLog,
    ModerationReport,
)
from security.results import ScanResult
from security.incident_notifications import notify_upload_incident


class UploadIncidentSource(StrEnum):

    PROFILE_AVATAR = "PROFILE_AVATAR"
    WORKSPACE_RESOURCE = "WORKSPACE_RESOURCE"
    SUPPORT_SCREENSHOT = "SUPPORT_SCREENSHOT"
    ADMIN_AVATAR = "ADMIN_AVATAR"


INCIDENT_EVENT = "MALWARE_UPLOAD_BLOCKED"


@transaction.atomic
def record_upload_incident(
    *,
    uploader,
    source,
    result,
):
    """Record a rejected threat without retaining file contents.

    Call only from trusted server-side upload handlers.

    This service never approves uploads or applies account
    restrictions. Persistence failures propagate to the caller,
    which must preserve the original upload rejection.
    """

    if not isinstance(result, ScanResult):
        raise ValidationError(
            "A structured scan result is required."
        )

    if not result.requires_incident:
        return None

    if not isinstance(source, UploadIncidentSource):
        raise ValidationError(
            "Invalid upload incident source."
        )

    User = get_user_model()

    if (
        not isinstance(uploader, User)
        or not uploader.is_authenticated
        or not uploader.is_active
        or uploader.pk is None
    ):
        raise ValidationError(
            "An active uploading account is required."
        )

    account = (
        User.objects.select_for_update()
        .filter(
            pk=uploader.pk,
            is_active=True,
        )
        .first()
    )

    if account is None:
        raise ValidationError(
            "Uploading account is unavailable."
        )

    if not result.sha256 or result.size_bytes < 1:
        raise ValidationError(
            "Incident requires a valid file fingerprint."
        )

    metadata = {
        "schema_version": 1,
        "target_type": ModerationReport.TargetType.USER.value,
        "target_id": account.pk,
        "reported_user_id": account.pk,
        "upload_source": source.value,
        "scan_status": result.status.value,
        "reason_code": result.reason_code,
        "scanner_backend": result.backend,
        "signature": result.signature,
        "sha256": result.sha256,
        "size_bytes": result.size_bytes,
        "upload_outcome": "BLOCKED",
    }

    report = ModerationReport(
        origin=ModerationReport.Origin.SYSTEM,
        reporter=None,
        target_type=ModerationReport.TargetType.USER,
        target_id=account.pk,
        reason=ModerationReport.Reason.MALWARE,
        status=ModerationReport.Status.PENDING,
        description=(
            "An upload was blocked by the automated "
            "security system after potentially unsafe "
            "content was detected. Human review is required."
        ),
        evidence_snapshot=json.dumps(
            metadata,
            ensure_ascii=True,
            sort_keys=True,
        ),
    )

    report.full_clean()
    report.save()

    ModerationAuditLog.objects.create(
        actor=None,
        report=report,
        event_type=INCIDENT_EVENT,
        details=metadata,
    )

    notify_upload_incident(
        report=report,
    )

    return report
