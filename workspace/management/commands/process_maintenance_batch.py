"""Run bounded, independently guarded DeCode maintenance batches."""

import logging

from django.core.management.base import BaseCommand, CommandError

from media_security.maintenance import (
    DEFAULT_MEDIA_BATCH_LIMIT,
    MAX_MEDIA_BATCH_LIMIT,
    process_media_maintenance,
)
from newsletter.outbox import process_due_outbox_jobs
from workspace.services.storage_deletion_worker import process_storage_deletion_batch
from workspace.services.storage_upload_recovery import reconcile_expired_upload_recoveries


logger = logging.getLogger(__name__)


class Command(BaseCommand):

    help = (
        "Run bounded workspace, newsletter and optional "
        "Chat and Community media maintenance."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--deletion-limit",
            type=int,
            default=25,
        )

        parser.add_argument(
            "--newsletter-limit",
            type=int,
            default=20,
        )

        parser.add_argument(
            "--media-limit",
            type=int,
            default=DEFAULT_MEDIA_BATCH_LIMIT,
        )

        parser.add_argument(
            "--include-media",
            action="store_true",
            help="Enable Chat and Community media maintenance.",
        )

    def handle(self, *args, **options):

        deletion_limit = options["deletion_limit"]
        newsletter_limit = options["newsletter_limit"]
        media_limit = options["media_limit"]

        if not 1 <= deletion_limit <= 100:

            raise CommandError(
                "--deletion-limit must be between 1 and 100."
            )

        if not 1 <= newsletter_limit <= 100:

            raise CommandError(
                "--newsletter-limit must be between 1 and 100."
            )

        if not 1 <= media_limit <= MAX_MEDIA_BATCH_LIMIT:

            raise CommandError(
                "--media-limit must be between 1 and 25."
            )

        errors = []

        try:

            count = process_storage_deletion_batch(
                limit=deletion_limit
            )

            self.stdout.write(
                f"Storage deletion tasks processed: {count}"
            )

        except Exception:

            logger.error(
                "Storage deletion maintenance failed "
                "(details redacted)"
            )

            errors.append("storage deletion")

        try:

            count = reconcile_expired_upload_recoveries()

            self.stdout.write(
                f"Expired upload leases reconciled: {count}"
            )

        except Exception:

            logger.error(
                "Upload lease reconciliation failed "
                "(details redacted)"
            )

            errors.append("upload lease reconciliation")

        try:

            result = process_due_outbox_jobs(
                limit=newsletter_limit
            )

            self.stdout.write(
                "Newsletter jobs: "
                + ", ".join(
                    f"{key}={value}"
                    for key, value in sorted(result.items())
                )
            )

        except Exception:

            logger.error(
                "Newsletter outbox maintenance failed "
                "(details redacted)"
            )

            errors.append("newsletter outbox")

        if options["include_media"]:

            try:

                media = process_media_maintenance(
                    limit=media_limit,
                    execute=True,
                )

                for name, counts in media["batches"].items():

                    self.stdout.write(
                        f"Media {name}: "
                        + ", ".join(
                            f"{key}={value}"
                            for key, value in sorted(counts.items())
                        )
                    )

                errors.extend(
                    f"media {name}"
                    for name in media["errors"]
                )

                interrupted = media["batches"].get(
                    "interrupted_uploads",
                    {},
                )

                if interrupted.get("stale_reserved", 0):

                    self.stdout.write(
                        self.style.WARNING(
                            "Interrupted media reservations "
                            "require review. Quota retained."
                        )
                    )

            except Exception:

                logger.error(
                    "Media maintenance failed "
                    "(details redacted)"
                )

                errors.append("media maintenance")

        if errors:

            raise CommandError(
                "Maintenance failed for: "
                + ", ".join(errors)
                + ". Review server logs."
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Maintenance batch completed."
            )
        )
