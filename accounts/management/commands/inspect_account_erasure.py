import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.erasure_inspection import inspect_account_erasure


class Command(BaseCommand):
    help = "Inspect account media erasure dependencies without modifying data."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, required=True)

    def handle(self, *args, **options):
        try:
            result = inspect_account_erasure(
                user_id=options["user_id"],
            )
        except (ValueError, get_user_model().DoesNotExist):
            raise CommandError("Invalid or unavailable account.") from None

        self.stdout.write(
            json.dumps(result, indent=2, sort_keys=True)
        )
