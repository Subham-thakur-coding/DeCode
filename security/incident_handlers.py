"""Trusted upload rejection integration."""

import logging

from security.incidents import (
    UploadIncidentSource,
    record_upload_incident,
)
from security.results import ScanResult


logger = logging.getLogger(__name__)


def handle_upload_rejection(*, request, source, result):
    """Record a threat once per upload source in a request.

    Reporting failures must never authorize a rejected upload.
    Do not log filenames, payloads or scanner signatures.
    """

    if not isinstance(result, ScanResult):
        return None

    if not result.requires_incident:
        return None

    if not isinstance(source, UploadIncidentSource):
        logger.error("Invalid upload incident source.")
        return None

    attempts = getattr(
        request,
        "_decode_upload_incident_attempts",
        None,
    )

    if attempts is None:
        attempts = set()
        request._decode_upload_incident_attempts = attempts

    if source in attempts:
        return None

    attempts.add(source)

    try:
        return record_upload_incident(
            uploader=request.user,
            source=source,
            result=result,
        )

    except Exception:
        logger.error(
            "Upload incident persistence failed: source=%s",
            source.value,
        )
        return None
