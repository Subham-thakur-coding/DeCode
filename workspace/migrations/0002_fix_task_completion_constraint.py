
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("workspace", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="projecttask",
            name="ws_task_done_timestamp",
        ),
        migrations.AddConstraint(
            model_name="projecttask",
            constraint=models.CheckConstraint(
                condition=(
                    Q(status="DONE", completed_at__isnull=False)
                    | ~Q(status="DONE", completed_at__isnull=False)
                ),
                name="ws_task_done_timestamp",
            ),
        ),
    ]
