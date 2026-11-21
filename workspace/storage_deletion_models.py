
import uuid

from django.db import models
from django.utils import timezone


class StorageDeletionTask(models.Model):
    """
    Durable record of a private file that needs deletion.

    This model only stores deletion instructions. Creating a task
    does not delete the physical file.

    Storage identity must be verified by the cleanup processor
    before any physical deletion is attempted.
    """

    class StorageBackend(models.TextChoices):
        LOCAL = "LOCAL", "Local private storage"
        APPWRITE = "APPWRITE", "Appwrite private storage"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    storage_backend = models.CharField(
        max_length=20,
        choices=StorageBackend.choices,
    )

    storage_identity = models.CharField(
        max_length=500,
    )

    file_name = models.CharField(
        max_length=500,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    attempts = models.PositiveIntegerField(
        default=0,
    )

    next_attempt_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
    )

    lease_expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    lease_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )

    last_error_code = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["created_at", "id"]

        indexes = [
            models.Index(
                fields=[
                    "status",
                    "next_attempt_at",
                ],
                name="ws_del_status_due_idx",
            ),
            models.Index(
                fields=[
                    "status",
                    "lease_expires_at",
                ],
                name="ws_del_status_lease_idx",
            ),
        ]

    def __str__(self):
        return (
            f"Storage deletion {self.pk} "
            f"({self.status})"
        )
