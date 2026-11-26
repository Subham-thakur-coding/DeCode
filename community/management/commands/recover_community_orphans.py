from django.core.exceptions import ValidationError
from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from community.media_recovery import (
    DEFAULT_RECOVERY_LIMIT,
    recover_community_orphans,
)


class Command(BaseCommand):

    help = (
        "Identify stale unbound Community photographs "
        "and optionally schedule them for cleanup. "
        "Dry-run by default. No remote deletion."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--execute",
            action="store_true",
            help="Schedule eligible objects for cleanup.",
        )

        parser.add_argument(
            "--limit",
            type=int,
            default=DEFAULT_RECOVERY_LIMIT,
            help="Maximum reservations to inspect (1-100).",
        )

    def handle(self, *args, **options):

        try:

            result = recover_community_orphans(
                execute=options["execute"],
                limit=options["limit"],
            )

        except ValidationError as exc:

            raise CommandError(
                "; ".join(exc.messages)
            ) from exc

        mode = (
            "DRY RUN"
            if result["dry_run"]
            else "EXECUTE"
        )

        self.stdout.write(
            f"Mode: {mode}"
        )

        self.stdout.write(
            f"Candidates: {result['candidates']}"
        )

        self.stdout.write(
            f"Scheduled: {result['scheduled']}"
        )

        self.stdout.write(
            f"Skipped: {result['skipped']}"
        )

        self.stdout.write(
            "Remote storage operations: NONE"
        )

        self.stdout.write(
            "Storage quota released: NONE"
        )
