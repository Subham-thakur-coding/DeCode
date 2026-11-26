from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from chat.media_recovery import recover_chat_orphans


class Command(BaseCommand):

    help = (
        "Inspect or schedule stale unbound Chat media. "
        "Defaults to dry-run mode."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--execute",
            action="store_true",
        )

        parser.add_argument(
            "--limit",
            type=int,
            default=25,
        )

    def handle(self, *args, **options):

        try:
            result = recover_chat_orphans(
                limit=options["limit"],
                execute=options["execute"],
            )

        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            "Mode: "
            + (
                "EXECUTE"
                if result["executed"]
                else "DRY RUN"
            )
        )

        self.stdout.write(
            f"Selected: {result['selected']}"
        )

        self.stdout.write(
            f"Scheduled: {result['scheduled']}"
        )

        self.stdout.write(
            f"Skipped: {result['skipped']}"
        )

        self.stdout.write(
            "Physical R2 deletion: NOT PERFORMED"
        )
