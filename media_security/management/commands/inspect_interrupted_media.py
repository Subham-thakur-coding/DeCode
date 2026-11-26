from django.core.management.base import BaseCommand, CommandError

from media_security.interrupted_uploads import (
    DEFAULT_INSPECTION_LIMIT,
    inspect_interrupted_uploads,
)


class Command(BaseCommand):

    help = (
        "Inspect interrupted media reservations without "
        "changing database state or accessing R2."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--limit",
            type=int,
            default=DEFAULT_INSPECTION_LIMIT,
        )

    def handle(self, *args, **options):

        try:

            result = inspect_interrupted_uploads(
                limit=options["limit"],
            )

        except ValueError as exc:

            raise CommandError(str(exc)) from exc

        self.stdout.write(
            "Mode: READ-ONLY INSPECTION"
        )

        for key in (
            "stale_reserved",
            "retained_bytes",
            "selected",
            "has_more",
        ):
            self.stdout.write(
                f"{key}: {result[key]}"
            )

        for item in result["reservations"]:

            self.stdout.write(
                f"reservation={item['id']} "
                f"scope={item['scope']} "
                f"bytes={item['size']} "
                f"updated_at={item['updated_at'].isoformat()}"
            )

        if result["stale_reserved"]:

            self.stdout.write(
                self.style.WARNING(
                    "Interrupted reservations require review. "
                    "Storage quota remains retained."
                )
            )

        self.stdout.write(
            "Automatic release: DISABLED"
        )

        self.stdout.write(
            "Remote storage operations: NONE"
        )
