
"""
Durable storage deletion task lifecycle.

This module manages database task states only.

It does not delete physical files, access Appwrite,
or perform filesystem operations.

Task claims use conditional database updates so that
the implementation does not depend on SELECT FOR UPDATE.
"""

import uuid
from datetime import timedelta

from django.db.models import Case, F, Q, Value, When
from django.utils import timezone

from workspace.storage_deletion_models import StorageDeletionTask


LEASE_DURATION = timedelta(minutes=5)
MAX_ATTEMPTS = 10
MAX_RETRY_DELAY = timedelta(hours=24)

EXPIRED_FINAL_ATTEMPT_ERROR = "LEASE_EXPIRED_MAX_ATTEMPTS"


def calculate_retry_delay(attempts):
    """
    Return an exponential retry delay capped at 24 hours.
    """
    attempts = max(1, int(attempts))

    minutes = min(
        2 ** min(attempts - 1, 11),
        int(MAX_RETRY_DELAY.total_seconds() // 60),
    )

    return timedelta(minutes=minutes)


def _eligible_claim_filter(now):
    """
    Find due pending tasks or processing tasks whose
    leases have expired.

    Tasks that reached the attempt limit are excluded.
    """
    return (
        Q(attempts__lt=MAX_ATTEMPTS)
        &
        (
            Q(
                status=StorageDeletionTask.Status.PENDING,
                next_attempt_at__lte=now,
            )
            |
            Q(
                status=StorageDeletionTask.Status.PROCESSING,
                lease_expires_at__lte=now,
            )
        )
    )


def reconcile_expired_deletion_tasks():
    """
    Mark interrupted final attempts as terminal failures.

    Only tasks with expired leases and exhausted attempts
    are updated.

    The conditional UPDATE is atomic. A task reclaimed
    or completed before this update will not be changed.

    Returns the number of tasks transitioned to FAILED.

    This function does not delete physical files.
    """
    now = timezone.now()

    return (
        StorageDeletionTask.objects
        .filter(
            status=StorageDeletionTask.Status.PROCESSING,
            attempts__gte=MAX_ATTEMPTS,
            lease_expires_at__lte=now,
        )
        .update(
            status=StorageDeletionTask.Status.FAILED,
            lease_token=None,
            lease_expires_at=None,
            last_error_code=EXPIRED_FINAL_ATTEMPT_ERROR,
            updated_at=now,
        )
    )


def claim_next_deletion_task():
    """
    Claim one eligible deletion task.

    Before claiming work, reconcile interrupted final
    attempts so exhausted tasks do not remain stuck.

    The conditional UPDATE is the claim's atomic
    ownership decision.

    Returns:
        (task, lease_token) on success.
        None when no task can be claimed.

    This function does not perform physical deletion.
    """
    reconcile_expired_deletion_tasks()

    now = timezone.now()

    candidate_ids = list(
        StorageDeletionTask.objects
        .filter(_eligible_claim_filter(now))
        .order_by(
            "next_attempt_at",
            "created_at",
            "id",
        )
        .values_list("pk", flat=True)[:20]
    )

    for candidate_id in candidate_ids:
        lease_token = uuid.uuid4()

        updated = (
            StorageDeletionTask.objects
            .filter(pk=candidate_id)
            .filter(_eligible_claim_filter(now))
            .update(
                status=StorageDeletionTask.Status.PROCESSING,
                lease_token=lease_token,
                lease_expires_at=now + LEASE_DURATION,
                attempts=F("attempts") + 1,
                updated_at=now,
            )
        )

        if updated == 1:
            task = StorageDeletionTask.objects.get(
                pk=candidate_id,
            )

            return task, lease_token

    return None


def claim_specific_deletion_task(*, task_id):
    """
    Claim one specific eligible deletion task.

    Returns:
        (task, lease_token) on success.
        None if the task is not eligible.

    Uses a conditional database UPDATE to prevent
    competing workers from acquiring the same lease.
    """
    now = timezone.now()
    lease_token = uuid.uuid4()

    updated = (
        StorageDeletionTask.objects
        .filter(pk=task_id)
        .filter(_eligible_claim_filter(now))
        .update(
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=lease_token,
            lease_expires_at=now + LEASE_DURATION,
            attempts=F("attempts") + 1,
            updated_at=now,
        )
    )

    if updated != 1:
        return None

    task = StorageDeletionTask.objects.get(
        pk=task_id,
    )

    return task, lease_token

def complete_deletion_task(*, task_id, lease_token):
    """
    Complete a task only when the supplied lease
    token is still valid.

    Returns True only when the update succeeds.
    """
    now = timezone.now()

    updated = (
        StorageDeletionTask.objects
        .filter(
            pk=task_id,
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=lease_token,
            lease_expires_at__gt=now,
        )
        .update(
            status=StorageDeletionTask.Status.COMPLETED,
            completed_at=now,
            lease_token=None,
            lease_expires_at=None,
            last_error_code="",
            updated_at=now,
        )
    )

    return updated == 1


def _validate_error_code(error_code):
    """
    Permit only sanitized machine-readable error codes.

    Never store raw exception messages, API responses,
    credentials, or user-provided text.
    """
    if not isinstance(error_code, str):
        raise ValueError("Invalid error code.")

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
            "Error code must contain only uppercase "
            "ASCII letters, digits, and underscores."
        )


def fail_deletion_task(
    *,
    task_id,
    lease_token,
    error_code,
):
    """
    Record a failed deletion attempt.

    The database update computes the next status
    and retry time from the current attempt count.

    A stale or expired lease cannot update the task.

    Returns True only when the update succeeds.
    """
    _validate_error_code(error_code)

    now = timezone.now()

    retry_schedule = Case(
        *[
            When(
                attempts=attempt,
                then=Value(
                    now + calculate_retry_delay(attempt)
                ),
            )
            for attempt in range(1, MAX_ATTEMPTS)
        ],
        default=F("next_attempt_at"),
        output_field=StorageDeletionTask._meta.get_field(
            "next_attempt_at"
        ),
    )

    updated = (
        StorageDeletionTask.objects
        .filter(
            pk=task_id,
            status=StorageDeletionTask.Status.PROCESSING,
            lease_token=lease_token,
            lease_expires_at__gt=now,
        )
        .update(
            status=Case(
                When(
                    attempts__gte=MAX_ATTEMPTS,
                    then=Value(
                        StorageDeletionTask.Status.FAILED
                    ),
                ),
                default=Value(
                    StorageDeletionTask.Status.PENDING
                ),
                output_field=StorageDeletionTask._meta.get_field(
                    "status"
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
