
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Connection(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_connections",
    )

    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_connections",
    )

    # Always store the smaller user ID first.
    # This ensures a pair of users has only one connection record.
    user_low = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        editable=False,
    )

    user_high = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        editable=False,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.CheckConstraint(
                condition=~Q(sender=F("receiver")),
                name="connection_no_self",
            ),
            models.CheckConstraint(
                condition=Q(user_low__lt=F("user_high")),
                name="connection_ordered_pair",
            ),
            models.UniqueConstraint(
                fields=["user_low", "user_high"],
                name="connection_unique_pair",
            ),
        ]

    def clean(self):
        super().clean()

        if self.sender_id and self.receiver_id:
            if self.sender_id == self.receiver_id:
                raise ValidationError(
                    "You cannot connect with yourself."
                )

            self.user_low_id = min(
                self.sender_id,
                self.receiver_id,
            )

            self.user_high_id = max(
                self.sender_id,
                self.receiver_id,
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.sender.email} → {self.receiver.email} "
            f"({self.status})"
        )
