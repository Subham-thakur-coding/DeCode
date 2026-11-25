
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from projects.models import Project, ProjectMembership

from .storage import WorkspacePrivateStorage


# ==========================================================
# WORKSPACE PRIVATE RESOURCE FILE PATH
# ==========================================================


def workspace_resource_upload_path(instance, filename):
    """
    Generate a unique filename for each uploaded resource.

    The original filename is not used as the storage filename.
    """

    extension = Path(filename).suffix.lower()

    return (
        f"projects/{instance.project_id}/resources/"
        f"{uuid.uuid4().hex}{extension}"
    )


# ==========================================================
# PROJECT TASK
# ==========================================================


class ProjectTask(models.Model):

    class Status(models.TextChoices):
        TODO = "TODO", "To Do"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        IN_REVIEW = "IN_REVIEW", "In Review"
        DONE = "DONE", "Done"

    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        URGENT = "URGENT", "Urgent"

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="workspace_tasks",
    )

    title = models.CharField(
        max_length=200,
    )

    description = models.TextField(
        blank=True,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.TODO,
        db_index=True,
    )

    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
        db_index=True,
    )

    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="assigned_workspace_tasks",
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_workspace_tasks",
    )

    due_date = models.DateField(
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["due_date", "-created_at"]

        indexes = [
            models.Index(
                fields=["project", "status"],
                name="ws_task_proj_status_idx",
            ),
            models.Index(
                fields=["project", "assigned_to"],
                name="ws_task_proj_assign_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        status="DONE",
                        completed_at__isnull=False,
                    )
                    |
                    (
                        ~Q(status="DONE")
                        & Q(completed_at__isnull=True)
                    )
                ),
                name="ws_task_done_timestamp",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.assigned_to_id is not None
            and self.project_id is not None
        ):
            is_member = ProjectMembership.objects.filter(
                project_id=self.project_id,
                user_id=self.assigned_to_id,
            ).exists()

            if not is_member:
                raise ValidationError({
                    "assigned_to": (
                        "Tasks can only be assigned to accepted "
                        "members of this project."
                    )
                })

        if (
            self.status == self.Status.DONE
            and self.completed_at is None
        ):
            self.completed_at = timezone.now()

        elif self.status != self.Status.DONE:
            self.completed_at = None

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.project.title} — {self.title}"


# ==========================================================
# PROJECT ACTIVITY TIMELINE
# ==========================================================


class ProjectActivity(models.Model):
    """
    Persistent activity history for a project workspace.

    Activity records survive task deletion.
    """

    class Action(models.TextChoices):
        TASK_CREATED = "TASK_CREATED", "Task created"
        TASK_UPDATED = "TASK_UPDATED", "Task updated"
        TASK_ASSIGNED = "TASK_ASSIGNED", "Task assigned"

        TASK_STATUS_CHANGED = (
            "TASK_STATUS_CHANGED",
            "Task status changed",
        )

        TASK_COMPLETED = "TASK_COMPLETED", "Task completed"
        TASK_REOPENED = "TASK_REOPENED", "Task reopened"
        TASK_DELETED = "TASK_DELETED", "Task deleted"

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="workspace_activities",
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="workspace_activities",
    )

    task = models.ForeignKey(
        ProjectTask,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="activities",
    )

    task_id_snapshot = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        editable=False,
    )

    task_title = models.CharField(
        max_length=200,
        blank=True,
    )

    action = models.CharField(
        max_length=30,
        choices=Action.choices,
        db_index=True,
    )

    details = models.JSONField(
        default=dict,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        ordering = ["-created_at", "-id"]

        indexes = [
            models.Index(
                fields=["project", "-created_at"],
                name="ws_activity_proj_time_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.project.title} - "
            f"{self.get_action_display()}"
        )


# ==========================================================
# WORKSPACE FILES AND RESOURCES
# ==========================================================


from security.querysets import ProtectedUploadManager


class WorkspaceResource(models.Model):
    """
    Files and external links shared inside a project workspace.

    Files use dedicated private storage.
    Access must be enforced by workspace views and services.
    """

    objects = ProtectedUploadManager()


    class ResourceType(models.TextChoices):
        FILE = "FILE", "File"
        LINK = "LINK", "Link"

    ALLOWED_EXTENSIONS = [
        "pdf",
        "txt",
        "md",
        "csv",
        "png",
        "jpg",
        "jpeg",
        "webp",
        "zip",
    ]

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="workspace_resources",
    )

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="uploaded_workspace_resources",
    )

    title = models.CharField(
        max_length=200,
    )

    description = models.TextField(
        blank=True,
    )

    resource_type = models.CharField(
        max_length=10,
        choices=ResourceType.choices,
    )

    file = models.FileField(
        storage=WorkspacePrivateStorage(),
        upload_to=workspace_resource_upload_path,
        validators=[
            FileExtensionValidator(
                allowed_extensions=ALLOWED_EXTENSIONS,
            ),
        ],
        max_length=500,
        blank=True,
    )

    storage_backend = models.CharField(
        max_length=20,
        blank=True,
        default="",
        choices=[
            ("LOCAL", "Local private storage"),
            ("APPWRITE", "Appwrite private storage"),
        ],
    )

    storage_identity = models.CharField(
        max_length=500,
        blank=True,
        default="",
    )

    external_url = models.URLField(
        max_length=1000,
        blank=True,
    )

    original_filename = models.CharField(
        max_length=255,
        blank=True,
    )

    file_size = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"
        ordering = ["-created_at", "-id"]

        indexes = [
            models.Index(
                fields=["project", "-created_at"],
                name="ws_resource_proj_time_idx",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.resource_type == self.ResourceType.FILE:

            if not self.file:
                errors["file"] = (
                    "A file is required for file resources."
                )

            if self.external_url:
                errors["external_url"] = (
                    "File resources cannot contain "
                    "an external URL."
                )

            if self.file:
                max_size = settings.WORKSPACE_MAX_FILE_SIZE

                if self.file.size > max_size:
                    errors["file"] = (
                        "The file must not exceed 10 MB."
                    )

        elif self.resource_type == self.ResourceType.LINK:

            if not self.external_url:
                errors["external_url"] = (
                    "A URL is required for link resources."
                )

            if self.file:
                errors["file"] = (
                    "Link resources cannot contain "
                    "an uploaded file."
                )

        else:
            errors["resource_type"] = (
                "Invalid resource type."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """
        Preserve the original storage destination for file resources.

        New uploads record the backend and destination identity
        associated with their actual FieldFile storage instance.

        Existing resources retain their recorded identity.
        Legacy resources with unknown identity are not guessed.
        """
        from .services.storage_identity import (
            get_workspace_storage_identity,
        )

        if self.resource_type == self.ResourceType.FILE:
            field_file = self.file

            if field_file and not field_file._committed:
                backend, identity = get_workspace_storage_identity(
                    storage=field_file.storage,
                )

                self.storage_backend = backend
                self.storage_identity = identity

        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.project.title} - {self.title}"
