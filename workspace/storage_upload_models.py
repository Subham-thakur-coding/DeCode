
"""
Durable workspace upload intent journal.

Records private file uploads independently of WorkspaceResource.

An upload intent must be committed before the corresponding
physical file upload begins.

Upload ownership and recovery ownership are separate concepts.

IMPORTANT:
This model does not upload or delete physical files.

The ownership fields introduced here do not, by themselves,
authorize recovery workers to delete storage objects.
"""

import uuid

from django.db import models
from django.utils import timezone


class StorageUploadIntent(models.Model):
    """
    Durable record of a planned workspace file upload.

    The resource_id field is a snapshot rather than a foreign
    key because resources may be deleted independently.

    Upload ownership is tracked separately from recovery leases.
    """

    class StorageBackend(models.TextChoices):
        LOCAL = "LOCAL", "Local private storage"
        APPWRITE = "APPWRITE", "Appwrite private storage"

    class Status(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered"
        COMMITTED = "COMMITTED", "Committed"
        RECOVERING = "RECOVERING", "Recovering"
        RECOVERED = "RECOVERED", "Recovered"
        FAILED = "FAILED", "Failed"

    class UploadOwnerState(models.TextChoices):
        UNKNOWN = "UNKNOWN", "Unknown ownership"
        ACTIVE = "ACTIVE", "Active upload owner"
        RELEASED = "RELEASED", "Upload ownership released"
        FENCED = "FENCED", "Upload ownership fenced"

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
        default=Status.REGISTERED,
        db_index=True,
    )

    resource_id = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        db_index=True,
    )

    # ------------------------------------------------------
    # ORIGINAL UPLOAD OWNERSHIP
    # ------------------------------------------------------

    upload_owner_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )

    upload_owner_state = models.CharField(
        max_length=20,
        choices=UploadOwnerState.choices,
        default=UploadOwnerState.UNKNOWN,
        db_index=True,
    )

    # ------------------------------------------------------
    # RECOVERY RETRY AND LEASE OWNERSHIP
    # ------------------------------------------------------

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
                fields=["status", "next_attempt_at"],
                name="ws_upl_status_due_idx",
            ),
            models.Index(
                fields=["status", "lease_expires_at"],
                name="ws_upl_status_lease_idx",
            ),
        ]

    def __str__(self):
        return (
            f"Storage upload {self.pk} "
            f"({self.status})"
        )
