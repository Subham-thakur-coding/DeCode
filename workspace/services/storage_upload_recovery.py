
"""
DeCode durable workspace upload recovery lifecycle.

Database-only recovery operations:
- Claim eligible upload recovery intents.
- Exclude uploads with ACTIVE original ownership.
- Atomically fence RELEASED ownership when claiming recovery.
- Prevent duplicate claims while a lease is active.
- Reclaim expired recovery leases.
- Complete recovery using a valid lease token.
- Record failures with bounded exponential retry delays.
- Reconcile expired final-attempt recovery leases.

SECURITY BOUNDARY:

These functions do not read, upload, or delete physical files.

An ACTIVE upload must not become recovery-eligible merely
because it is old.

A RELEASED upload is fenced atomically when recovery claims it.

Legacy UNKNOWN ownership remains UNKNOWN for compatibility.
It must not be treated as proof of safe physical deletion.

Automatic physical cleanup remains disabled until storage
provenance and recovery safety are implemented and verified.
"""

import uuid
from datetime import timedelta

from django.db.models import Case, F, Q, Value, When
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent


RECOVERY_GRACE_PERIOD = timedelta(hours=1)
RECOVERY_LEASE_DURATION = timedelta(minutes=5)

MAX_RECOVERY_ATTEMPTS = 10
MAX_RETRY_DELAY = timedelta(hours=24)

EXPIRED_FINAL_ATTEMPT_ERROR = "LEASE_EXPIRED_MAX_ATTEMPTS"


def calculate_recovery_retry_delay(attempts):
    """
    Calculate bounded exponential retry delays.

    Attempt 1: 1 minute
    Attempt 2: 2 minutes
    Attempt 3: 4 minutes
    Attempt 4: 8 minutes
    """
    attempts = max(1, int(attempts))

    minutes = min(
        2 ** min(attempts - 1, 11),
        int(MAX_RETRY_DELAY.total_seconds() // 60),
    )

    return timedelta(minutes=minutes)


def _validate_error_code(error_code):
    """
    Accept only sanitized machine-readable error codes.

    Never store raw exceptions, credentials, API responses,
    or arbitrary user-controlled messages.
    """
    if not isinstance(error_code, str):
        raise ValueError("Invalid recovery error code.")

    if (
        not error_code
        or len(error_code) > 100
        or not all(
            character.isascii()
            and (
                character.isupper()
                or character.isdigit()
                or character == "_"
            )
            for character in error_code
        )
    ):
        raise ValueError(
            "Recovery error codes must contain only "
            "uppercase ASCII letters, digits, "
            "and underscores."
        )


def _eligible_recovery_filter(now):
    """
    Identify database-eligible recovery intents.

    REGISTERED:
        Must be older than the grace period, due,
        unleased, below the attempt limit, and not
        owned by an ACTIVE uploader.

    RECOVERING:
        Must have an expired recovery lease and
        remain below the attempt limit.

    Resource-linked intents are excluded.

    UNKNOWN ownership is retained for compatibility
    with existing legacy recovery tests.

    This filter does not authorize physical deletion.
    """
    cutoff = now - RECOVERY_GRACE_PERIOD

    return (
        Q(attempts__lt=MAX_RECOVERY_ATTEMPTS)
        &
        Q(resource_id__isnull=True)
        &
        ~Q(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            )
        )
        &
        (
            Q(
                status=StorageUploadIntent.Status.REGISTERED,
                created_at__lte=cutoff,
                next_attempt_at__lte=now,
                lease_token__isnull=True,
                lease_expires_at__isnull=True,
            )
            |
            Q(
                status=StorageUploadIntent.Status.RECOVERING,
                created_at__lte=cutoff,
                lease_expires_at__lte=now,
            )
        )
    )


def reconcile_expired_upload_recoveries():
    """
    Mark exhausted recovery leases as terminal failures.

    Only RECOVERING intents with expired leases,
    exhausted attempt counts, no linked resource,
    and no ACTIVE original owner are changed.

    Returns the number of reconciled intents.

    No physical storage operations occur.
    """
    now = timezone.now()

    return (
        StorageUploadIntent.objects
        .filter(
            status=StorageUploadIntent.Status.RECOVERING,
            attempts__gte=MAX_RECOVERY_ATTEMPTS,
            lease_expires_at__lte=now,
            resource_id__isnull=True,
        )
        .exclude(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            )
        )
        .update(
            status=StorageUploadIntent.Status.FAILED,
            lease_token=None,
            lease_expires_at=None,
            last_error_code=EXPIRED_FINAL_ATTEMPT_ERROR,
            updated_at=now,
        )
    )


def claim_specific_upload_recovery(*, intent_id):
    """
    Claim one eligible upload recovery intent.

    A conditional database UPDATE establishes exclusive
    recovery ownership.

    ACTIVE original upload owners are excluded.

    RELEASED ownership is changed to FENCED atomically
    with the recovery status and lease assignment.

    Legacy UNKNOWN ownership remains UNKNOWN.

    Already FENCED ownership remains FENCED.

    Returns:
        (intent, lease_token) when claimed.
        None when the intent is not eligible.

    This lease authorizes database recovery transitions,
    not physical file deletion.
    """
    now = timezone.now()
    lease_token = uuid.uuid4()

    updated = (
        StorageUploadIntent.objects
        .filter(pk=intent_id)
        .filter(_eligible_recovery_filter(now))
        .update(
            status=StorageUploadIntent.Status.RECOVERING,
            upload_owner_state=Case(
                When(
                    upload_owner_state=(
                        StorageUploadIntent
                        .UploadOwnerState.RELEASED
                    ),
                    then=Value(
                        StorageUploadIntent
                        .UploadOwnerState.FENCED
                    ),
                ),
                default=F("upload_owner_state"),
                output_field=(
                    StorageUploadIntent._meta.get_field(
                        "upload_owner_state"
                    )
                ),
            ),
            lease_token=lease_token,
            lease_expires_at=(
                now + RECOVERY_LEASE_DURATION
            ),
            attempts=F("attempts") + 1,
            updated_at=now,
        )
    )

    if updated != 1:
        return None

    intent = StorageUploadIntent.objects.get(
        pk=intent_id,
    )

    return intent, lease_token


def claim_next_upload_recovery():
    """
    Claim the next eligible upload recovery intent.

    Candidate discovery does not establish ownership.
    Each conditional UPDATE independently verifies
    eligibility before granting the lease.

    Returns:
        (intent, lease_token) or None.
    """
    reconcile_expired_upload_recoveries()

    now = timezone.now()

    candidate_ids = list(
        StorageUploadIntent.objects
        .filter(_eligible_recovery_filter(now))
        .order_by(
            "next_attempt_at",
            "created_at",
            "id",
        )
        .values_list("pk", flat=True)[:20]
    )

    for intent_id in candidate_ids:
        claimed = claim_specific_upload_recovery(
            intent_id=intent_id,
        )

        if claimed is not None:
            return claimed

    return None


def complete_upload_recovery(*, intent_id, lease_token):
    """
    Record successful database recovery.

    Completion requires:
    - A valid UUID recovery lease token.
    - RECOVERING status.
    - Matching recovery lease token.
    - An unexpired lease.
    - No linked resource.
    - No ACTIVE original upload owner.

    IMPORTANT:
    This function does not verify physical deletion.
    """
    if not isinstance(lease_token, uuid.UUID):
        return False

    now = timezone.now()

    updated = (
        StorageUploadIntent.objects
        .filter(
            pk=intent_id,
            status=StorageUploadIntent.Status.RECOVERING,
            lease_token=lease_token,
            lease_expires_at__gt=now,
            resource_id__isnull=True,
        )
        .exclude(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            )
        )
        .update(
            status=StorageUploadIntent.Status.RECOVERED,
            completed_at=now,
            lease_token=None,
            lease_expires_at=None,
            last_error_code="",
            updated_at=now,
        )
    )

    return updated == 1


def fail_upload_recovery(
    *,
    intent_id,
    lease_token,
    error_code,
):
    """
    Record a failed recovery attempt.

    A valid, unexpired recovery lease is required.

    ACTIVE original upload owners are excluded.

    Attempts below the limit return to REGISTERED
    with exponential backoff.

    Exhausted attempts transition to FAILED.

    Original ownership fencing is preserved.

    No physical file operations occur.
    """
    _validate_error_code(error_code)

    if not isinstance(lease_token, uuid.UUID):
        return False

    now = timezone.now()

    retry_schedule = Case(
        *[
            When(
                attempts=attempt,
                then=Value(
                    now + calculate_recovery_retry_delay(
                        attempt
                    )
                ),
            )
            for attempt in range(
                1,
                MAX_RECOVERY_ATTEMPTS,
            )
        ],
        default=F("next_attempt_at"),
        output_field=StorageUploadIntent._meta.get_field(
            "next_attempt_at"
        ),
    )

    updated = (
        StorageUploadIntent.objects
        .filter(
            pk=intent_id,
            status=StorageUploadIntent.Status.RECOVERING,
            lease_token=lease_token,
            lease_expires_at__gt=now,
            resource_id__isnull=True,
        )
        .exclude(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            )
        )
        .update(
            status=Case(
                When(
                    attempts__gte=MAX_RECOVERY_ATTEMPTS,
                    then=Value(
                        StorageUploadIntent.Status.FAILED
                    ),
                ),
                default=Value(
                    StorageUploadIntent.Status.REGISTERED
                ),
                output_field=(
                    StorageUploadIntent._meta.get_field(
                        "status"
                    )
                ),
            ),
            next_attempt_at=retry_schedule,
            lease_token=None,
            lease_expires_at=None,
            last_error_code=error_code,
            updated_at=now,
        )
    )

    return updated == 1
