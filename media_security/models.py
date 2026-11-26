import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class MediaQuotaLock(models.Model):
    id = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(id=1),
                name="media_quota_singleton",
            )
        ]


class MediaReservation(models.Model):

    class Scope(models.TextChoices):
        CHAT = "CHAT", "Chat"
        COMMUNITY = "COMMUNITY", "Community"

    class State(models.TextChoices):
        RESERVED = "RESERVED", "Reserved"
        STORED = "STORED", "Stored"
        CLEANUP = "CLEANUP", "Cleanup required"
        RELEASED = "RELEASED", "Released"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="media_reservations",
    )

    scope = models.CharField(
        max_length=12,
        choices=Scope.choices,
    )

    state = models.CharField(
        max_length=12,
        choices=State.choices,
        default=State.RESERVED,
    )

    size = models.PositiveBigIntegerField()

    object_key = models.CharField(
        max_length=100,
        unique=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    upload_attempted_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
    )

    class Meta:
        indexes = [
            models.Index(
                fields=["owner", "created_at"],
                name="media_owner_created_idx",
            ),
            models.Index(
                fields=["state", "owner"],
                name="media_state_owner_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=Q(size__gt=0),
                name="media_size_positive",
            ),
            models.CheckConstraint(
                condition=Q(
                    scope__in=["CHAT", "COMMUNITY"]
                ),
                name="media_scope_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    state__in=[
                        "RESERVED",
                        "STORED",
                        "CLEANUP",
                        "RELEASED",
                    ]
                ),
                name="media_state_valid",
            ),
        ]


class MediaRequestBudget(models.Model):

    month = models.DateField(
        unique=True,
        editable=False,
    )

    class_a_units = models.PositiveBigIntegerField(
        default=0,
    )

    class_b_units = models.PositiveBigIntegerField(
        default=0,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:

        ordering = ["-month"]

    def __str__(self):

        return f"Media request budget: {self.month}"
