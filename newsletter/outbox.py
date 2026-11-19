
import hashlib
import logging
import uuid

from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from .emails import (
    NewsletterEmailError,
    send_verification_email,
    send_welcome_email,
)
from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)


logger = logging.getLogger(__name__)

LEASE_SECONDS = 300
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3600


class OutboxConfigurationError(Exception):
    """Required newsletter configuration is invalid."""


class OutboxDeliveryObsolete(Exception):
    """The subscriber is no longer eligible for the email."""


def _event_token(subscriber, kind):
    if kind == NewsletterEmailOutbox.Kind.VERIFICATION:
        return subscriber.verification_token

    if kind == NewsletterEmailOutbox.Kind.WELCOME:
        return subscriber.unsubscribe_token

    raise ValueError("Unsupported newsletter email kind.")


def enqueue_newsletter_email(subscriber, kind):
    """
    Create an idempotent job for the subscriber's
    current token.

    The calling workflow is responsible for placing
    this operation inside its database transaction.
    """
    token = _event_token(subscriber, kind)

    raw_key = f"{subscriber.pk}:{kind}:{token}"

    idempotency_key = hashlib.sha256(
        raw_key.encode("utf-8")
    ).hexdigest()

    return NewsletterEmailOutbox.objects.get_or_create(
        idempotency_key=idempotency_key,
        defaults={
            "subscriber": subscriber,
            "kind": kind,
        },
    )


def _stale_before(now):
    return now - timedelta(seconds=LEASE_SECONDS)


def _eligible_jobs(now):
    """
    Return jobs eligible for a new delivery attempt.

    Exhausted jobs are excluded and finalized
    separately by recovery.
    """
    return (
        NewsletterEmailOutbox.objects
        .filter(attempts__lt=F("max_attempts"))
        .filter(
            Q(
                status=NewsletterEmailOutbox.Status.PENDING,
                next_attempt_at__lte=now,
            )
            |
            Q(
                status=NewsletterEmailOutbox.Status.PROCESSING,
                locked_at__lt=_stale_before(now),
            )
        )
    )


def recover_exhausted_outbox_jobs(now=None):
    """
    Finalize exhausted jobs that no worker currently owns.

    Eligible:
      - PENDING jobs with no remaining attempts.
      - PROCESSING jobs with no remaining attempts
        whose processing lease has expired.

    Active PROCESSING leases are preserved.

    Conditional UPDATE protects against concurrent
    recovery workers and claim operations.

    Returns the number of finalized jobs.
    """
    now = now or timezone.now()

    return (
        NewsletterEmailOutbox.objects
        .filter(
            attempts__gte=F("max_attempts"),
        )
        .filter(
            Q(
                status=NewsletterEmailOutbox.Status.PENDING,
            )
            |
            Q(
                status=NewsletterEmailOutbox.Status.PROCESSING,
                locked_at__lt=_stale_before(now),
            )
        )
        .update(
            status=NewsletterEmailOutbox.Status.FAILED,
            failed_at=now,
            locked_at=None,
            lock_token=None,
            updated_at=now,
        )
    )


def claim_outbox_job(job_id, now=None):
    """
    Atomically claim a due or abandoned job.

    The conditional UPDATE ensures that only one
    worker can claim a particular job at a time.

    Returns a job with a unique ownership token,
    or None if the job is not claimable.
    """
    now = now or timezone.now()
    lock_token = uuid.uuid4()

    updated = (
        _eligible_jobs(now)
        .filter(pk=job_id)
        .update(
            status=NewsletterEmailOutbox.Status.PROCESSING,
            locked_at=now,
            lock_token=lock_token,
            attempts=F("attempts") + 1,
            updated_at=now,
        )
    )

    if updated != 1:
        return None

    return NewsletterEmailOutbox.objects.get(
        pk=job_id,
        status=NewsletterEmailOutbox.Status.PROCESSING,
        lock_token=lock_token,
    )


def _owned_job_queryset(job):
    """
    Restrict updates to the worker that currently
    owns the processing lease.
    """
    return NewsletterEmailOutbox.objects.filter(
        pk=job.pk,
        status=NewsletterEmailOutbox.Status.PROCESSING,
        lock_token=job.lock_token,
    )


def _finish_job(job, *, sent=False, obsolete=False):
    """
    Complete or retry a job using a conditional
    ownership-checked UPDATE.

    Returns False if this worker lost ownership.
    """
    now = timezone.now()
    queryset = _owned_job_queryset(job)

    if sent:
        return bool(
            queryset.update(
                status=NewsletterEmailOutbox.Status.SENT,
                sent_at=now,
                failed_at=None,
                locked_at=None,
                lock_token=None,
                updated_at=now,
            )
        )

    if obsolete or job.attempts >= job.max_attempts:
        return bool(
            queryset.update(
                status=NewsletterEmailOutbox.Status.FAILED,
                failed_at=now,
                locked_at=None,
                lock_token=None,
                updated_at=now,
            )
        )

    delay = min(
        RETRY_BASE_SECONDS * (2 ** (job.attempts - 1)),
        RETRY_MAX_SECONDS,
    )

    return bool(
        queryset.update(
            status=NewsletterEmailOutbox.Status.PENDING,
            next_attempt_at=(
                now + timedelta(seconds=delay)
            ),
            locked_at=None,
            lock_token=None,
            updated_at=now,
        )
    )


def _public_url(route_name, token):
    """
    Construct a newsletter link from the configured
    public website origin.

    Production requires HTTPS.
    """
    origin = getattr(
        settings,
        "NEWSLETTER_PUBLIC_BASE_URL",
        "",
    ).strip().rstrip("/")

    parsed = urlsplit(origin)

    if (
        not origin
        or parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise OutboxConfigurationError(
            "NEWSLETTER_PUBLIC_BASE_URL must be "
            "an absolute website origin."
        )

    if not settings.DEBUG and parsed.scheme != "https":
        raise OutboxConfigurationError(
            "Production newsletter links require HTTPS."
        )

    path = reverse(
        route_name,
        kwargs={"token": token},
    )

    return f"{origin}{path}"


def _deliver_job(job):
    """
    Check current subscriber eligibility before
    calling the email backend.

    The hashed event key protects against delivery
    of jobs created for obsolete subscriber tokens.
    """
    try:
        subscriber = NewsletterSubscriber.objects.get(
            pk=job.subscriber_id
        )
    except NewsletterSubscriber.DoesNotExist as exc:
        raise OutboxDeliveryObsolete() from exc

    token = _event_token(subscriber, job.kind)

    expected_key = hashlib.sha256(
        (
            f"{subscriber.pk}:"
            f"{job.kind}:"
            f"{token}"
        ).encode("utf-8")
    ).hexdigest()

    if expected_key != job.idempotency_key:
        raise OutboxDeliveryObsolete()

    if job.kind == NewsletterEmailOutbox.Kind.VERIFICATION:
        if not subscriber.is_verification_token_valid:
            raise OutboxDeliveryObsolete()

        url = _public_url(
            "newsletter:verify",
            subscriber.verification_token,
        )

        return send_verification_email(
            subscriber=subscriber,
            verification_url=url,
        )

    if job.kind == NewsletterEmailOutbox.Kind.WELCOME:
        if not subscriber.is_verified:
            raise OutboxDeliveryObsolete()

        url = _public_url(
            "newsletter:unsubscribe",
            subscriber.unsubscribe_token,
        )

        return send_welcome_email(
            subscriber=subscriber,
            unsubscribe_url=url,
        )

    raise OutboxDeliveryObsolete()


def process_outbox_job(job_id):
    """
    Process one job without holding a database
    transaction open during email delivery.

    Results:
        sent    - email backend accepted the message
        retry   - failure with another attempt scheduled
        failed  - permanently failed or obsolete
        skipped - job unavailable or ownership lost

    A lost-ownership result does not mean that the
    external email backend did not deliver a message.
    """
    job = claim_outbox_job(job_id)

    if job is None:
        return "skipped"

    try:
        delivered = _deliver_job(job)

        if delivered is not True:
            raise NewsletterEmailError(
                "Email backend did not confirm sending."
            )

    except OutboxDeliveryObsolete:
        completed = _finish_job(
            job,
            obsolete=True,
        )

        return "failed" if completed else "skipped"

    except Exception:
        # Never log email addresses, tokens or URLs.
        logger.warning(
            "Newsletter outbox delivery attempt failed."
        )

        completed = _finish_job(job)

        if not completed:
            return "skipped"

        return (
            "failed"
            if job.attempts >= job.max_attempts
            else "retry"
        )

    completed = _finish_job(
        job,
        sent=True,
    )

    return "sent" if completed else "skipped"


def process_due_outbox_jobs(limit=20):
    """
    Recover exhausted jobs, then process a bounded
    batch of eligible jobs.

    Intended for a worker or scheduled command.
    """
    if (
        not isinstance(limit, int)
        or isinstance(limit, bool)
    ):
        raise ValueError("limit must be an integer.")

    if limit < 1 or limit > 100:
        raise ValueError(
            "limit must be between 1 and 100."
        )

    now = timezone.now()

    recovered = recover_exhausted_outbox_jobs(
        now=now
    )

    job_ids = list(
        _eligible_jobs(now)
        .order_by(
            "next_attempt_at",
            "created_at",
        )
        .values_list("pk", flat=True)[:limit]
    )

    results = {
        "sent": 0,
        "retry": 0,
        "failed": 0,
        "skipped": 0,
        "recovered": recovered,
    }

    for job_id in job_ids:
        result = process_outbox_job(job_id)
        results[result] += 1

    return results
