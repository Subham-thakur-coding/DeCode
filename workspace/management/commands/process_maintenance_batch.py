"""Run bounded, independently guarded DeCode maintenance batches.

Designed for invocation by an external trusted scheduler. Does not run
continuously, claim orphan uploads, or perform unsafe physical cleanup.
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from newsletter.outbox import process_due_outbox_jobs
from workspace.services.storage_deletion_worker import process_storage_deletion_batch
from workspace.services.storage_upload_recovery import reconcile_expired_upload_recoveries

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run one bounded storage deletion, upload lease, and newsletter maintenance pass."

    def add_arguments(self, parser):
        parser.add_argument("--deletion-limit", type=int, default=25)
        parser.add_argument("--newsletter-limit", type=int, default=20)

    def handle(self, *args, **options):
        deletion_limit = options["deletion_limit"]
        newsletter_limit = options["newsletter_limit"]
        if not 1 <= deletion_limit <= 100:
            raise CommandError("--deletion-limit must be between 1 and 100.")
        if not 1 <= newsletter_limit <= 100:
            raise CommandError("--newsletter-limit must be between 1 and 100.")

        errors = []
        try:
            count = process_storage_deletion_batch(limit=deletion_limit)
            self.stdout.write(f"Storage deletion tasks processed: {count}")
        except Exception:
            logger.error("Storage deletion maintenance failed (details redacted)")
            errors.append("storage deletion")

        try:
            count = reconcile_expired_upload_recoveries()
            self.stdout.write(f"Expired upload leases reconciled: {count}")
        except Exception:
            logger.error("Upload lease reconciliation failed (details redacted)")
            errors.append("upload lease reconciliation")

        try:
            result = process_due_outbox_jobs(limit=newsletter_limit)
            self.stdout.write(
                "Newsletter jobs: "
                + ", ".join(f"{key}={value}" for key, value in sorted(result.items()))
            )
        except Exception:
            logger.error("Newsletter outbox maintenance failed (details redacted)")
            errors.append("newsletter outbox")

        if errors:
            raise CommandError(
                "Maintenance failed for: " + ", ".join(errors)
                + ". Review server logs."
            )
        self.stdout.write(self.style.SUCCESS("Maintenance batch completed."))
