
"""
Process pending newsletter email outbox jobs.

Usage:
    python manage.py process_newsletter_outbox

    python manage.py process_newsletter_outbox --limit 50

This command processes one bounded batch per invocation.

It is intended to be called by a trusted scheduler
or worker process. It does not run continuously.
"""

import logging

from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from newsletter.outbox import process_due_outbox_jobs


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Process a bounded batch of due newsletter "
        "email outbox jobs."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=20,
            metavar="N",
            help=(
                "Maximum number of eligible jobs "
                "to process (1-100; default: 20)."
            ),
        )

    def handle(self, *args, **options):
        limit = options["limit"]

        if limit < 1 or limit > 100:
            raise CommandError(
                "--limit must be between 1 and 100."
            )

        try:
            results = process_due_outbox_jobs(
                limit=limit
            )

        except Exception as exc:
            logger.error(
                "Newsletter outbox processing command failed."
            )

            raise CommandError(
                "Newsletter outbox processing failed. "
                "Check application logs."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                "Newsletter outbox batch completed."
            )
        )

        self.stdout.write(
            f"Sent: {results['sent']}"
        )
        self.stdout.write(
            f"Retry scheduled: {results['retry']}"
        )
        self.stdout.write(
            f"Failed: {results['failed']}"
        )
        self.stdout.write(
            f"Skipped: {results['skipped']}"
        )
        self.stdout.write(
            f"Recovered: {results['recovered']}"
        )
