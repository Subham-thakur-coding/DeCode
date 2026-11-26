from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from media_security.recovery import (
    inspect_media_recovery,
    recover_pending_cleanup,
    DEFAULT_BATCH_SIZE,
)


class Command(BaseCommand):

    help = (
        "Inspect media reservations or retry "
        "previously approved pending cleanup."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--execute",
            action="store_true",
            help="Perform actual R2 cleanup operations.",
        )

        parser.add_argument(
            "--limit",
            type=int,
            default=DEFAULT_BATCH_SIZE,
        )

    def handle(self, *args, **options):

        execute = options["execute"]
        limit = options["limit"]

        try:
            result = recover_pending_cleanup(
                limit=limit,
                execute=execute,
            )

        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        inspection = inspect_media_recovery()

        self.stdout.write(
            "Mode: EXECUTE"
            if execute
            else "Mode: INSPECTION ONLY"
        )

        for key, value in inspection.items():
            self.stdout.write(
                f"{key}: {value}"
            )

        for key, value in result.items():
            self.stdout.write(
                f"batch_{key}: {value}"
            )

        if result["retained"]:
            self.stdout.write(
                self.style.WARNING(
                    "Unconfirmed deletions remain counted "
                    "against storage quotas."
                )
            )

        self.stdout.write(
            "Reserved and stored objects: "
            "NOT AUTOMATICALLY DELETED"
        )
