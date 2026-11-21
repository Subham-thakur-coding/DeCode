"""Process one bounded batch of durable workspace deletion tasks.

Invoke through a trusted scheduler; this command does not start a daemon.
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from workspace.services.storage_deletion_worker import (
    process_storage_deletion_batch,
)

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process a bounded batch of durable workspace storage deletions."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=25, metavar="N",
            help="Maximum deletion tasks to process (1-100; default 25).",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1 or limit > 100:
            raise CommandError("--limit must be between 1 and 100.")

        try:
            processed = process_storage_deletion_batch(limit=limit)
        except Exception as exc:
            logger.exception("Workspace deletion batch failed.")
            raise CommandError(
                "Workspace deletion batch failed. Check application logs."
            ) from exc

        self.stdout.write(self.style.SUCCESS(
            f"Workspace deletion batch completed. Processed: {processed}"
        ))
