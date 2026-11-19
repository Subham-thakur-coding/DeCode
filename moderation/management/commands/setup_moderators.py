
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


GROUP_NAME = "DeCode Moderators"

REQUIRED_PERMISSIONS = (
    "review_reports",
    "manage_moderation",
    "view_moderation_audit",
)


class Command(BaseCommand):
    help = (
        "Create or update the DeCode Moderators group "
        "with its required moderation permissions."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        permissions = list(
            Permission.objects.filter(
                content_type__app_label="moderation",
                content_type__model="moderationreport",
                codename__in=REQUIRED_PERMISSIONS,
            ).select_related("content_type")
        )

        found_codenames = {
            permission.codename
            for permission in permissions
        }

        missing = set(REQUIRED_PERMISSIONS) - found_codenames

        if missing:
            raise CommandError(
                "Required moderation permissions are missing: "
                + ", ".join(sorted(missing))
                + ". Run Django migrations first."
            )

        group, created = Group.objects.get_or_create(
            name=GROUP_NAME
        )

        # Keep the group restricted to the explicitly approved
        # moderation permissions.
        group.permissions.set(permissions)

        if created:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Created group: {GROUP_NAME}"
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Updated group: {GROUP_NAME}"
                )
            )

        self.stdout.write(
            "Assigned permissions:"
        )

        for codename in REQUIRED_PERMISSIONS:
            self.stdout.write(f"  - moderation.{codename}")

        self.stdout.write(
            self.style.SUCCESS(
                "Moderator group setup completed successfully."
            )
        )
