"""Reconcile exhausted upload-recovery leases without touching storage.

This command intentionally does not claim recoveries or delete files.
Physical upload cleanup is not yet authorized by the recovery contract.
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from workspace.services.storage_upload_recovery import (
    reconcile_expired_upload_recoveries,
)

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Reconcile exhausted upload-recovery leases (database-only)."

    def handle(self, *args, **options):
        try:
            reconciled = reconcile_expired_upload_recoveries()
        except Exception as exc:
            logger.exception("Upload lease reconciliation failed.")
            raise CommandError(
                "Upload lease reconciliation failed. Check application logs."
            ) from exc

        self.stdout.write(self.style.SUCCESS(
            f"Upload lease reconciliation completed. Reconciled: {reconciled}"
        ))
