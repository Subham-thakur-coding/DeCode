import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Provision the single verified DeCode production Superadmin."

    def handle(self, *args, **options):
        if os.getenv("DECODE_SUPERADMIN_PROVISION") != "CREATE_VERIFIED_SUPERADMIN":
            raise CommandError(
                "Superadmin provisioning is not authorized."
            )

        if settings.DEBUG:
            raise CommandError(
                "Superadmin provisioning requires DEBUG=False."
            )

        if connection.vendor != "postgresql":
            raise CommandError(
                "Superadmin provisioning requires PostgreSQL."
            )

        email = os.getenv("DECODE_SUPERADMIN_EMAIL", "").strip()

        if not email or "@" not in email:
            raise CommandError(
                "A valid administrator email must be configured."
            )

        User = get_user_model()

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s)",
                    [7348291051],
                )

            matches = list(
                User.objects.select_for_update()
                .filter(email__iexact=email)[:2]
            )

            if len(matches) != 1:
                raise CommandError(
                    "Exactly one matching account must exist."
                )

            user = matches[0]

            other_superusers_exist = (
                User.objects.filter(is_superuser=True)
                .exclude(pk=user.pk)
                .exists()
            )

            if other_superusers_exist:
                raise CommandError(
                    "Another production superuser exists. "
                    "No account was modified."
                )

            if not user.is_active:
                raise CommandError(
                    "The account must be active."
                )

            if not user.is_email_verified:
                raise CommandError(
                    "The account must have a verified email."
                )

            if not user.has_usable_password():
                raise CommandError(
                    "The account must have a usable password."
                )

            if user.is_staff and user.is_superuser:
                self.stdout.write(
                    self.style.SUCCESS(
                        "The production Superadmin is already configured."
                    )
                )
                return

            user.is_staff = True
            user.is_superuser = True
            user.save(update_fields=["is_staff", "is_superuser"])

        self.stdout.write(
            self.style.SUCCESS(
                "Production Superadmin provisioned successfully."
            )
        )
