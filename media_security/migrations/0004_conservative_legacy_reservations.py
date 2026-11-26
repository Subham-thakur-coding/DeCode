"""Preserve uncertain legacy upload reservations."""

from django.db import migrations
from django.db.models import F


def protect_legacy_reservations(apps, schema_editor):

    Reservation = apps.get_model(
        "media_security",
        "MediaReservation",
    )

    database = schema_editor.connection.alias

    return (
        Reservation.objects.using(database)
        .filter(
            state="RESERVED",
            upload_attempted_at__isnull=True,
        )
        .update(
            upload_attempted_at=F("created_at"),
        )
    )


class Migration(migrations.Migration):

    dependencies = [
        (
            "media_security",
            "0003_durable_upload_attempt",
        ),
    ]

    operations = [
        migrations.RunPython(
            protect_legacy_reservations,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
