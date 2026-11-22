"""Evaluate DeCode health and optionally report to Control."""

from django.core.management.base import BaseCommand, CommandError

from netvibe_control_integration.checks import (
    evaluate_application_health,
)
from netvibe_control_integration.health import report_health


class Command(BaseCommand):
    help = "Evaluate DeCode health; optionally report to NetVibe Control."

    def add_arguments(self, parser):
        parser.add_argument(
            "--send",
            action="store_true",
            help="Explicitly send the health result to Control.",
        )

    def handle(self, *args, **options):
        health = evaluate_application_health()

        self.stdout.write(
            f"DeCode health: {health.status}"
        )
        self.stdout.write(health.message)

        if not options["send"]:
            self.stdout.write(
                "Control reporting skipped (local evaluation only)."
            )
            return

        result = report_health(
            status=health.status,
            message=health.message,
        )

        if not result.success:
            raise CommandError(
                result.error or "Control reporting failed."
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Health report accepted by NetVibe Control."
            )
        )
