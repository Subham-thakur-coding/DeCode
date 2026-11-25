
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ModerationReport(models.Model):
    class Origin(models.TextChoices):
        USER = "USER", "User report"
        SYSTEM = "SYSTEM", "Automated security report"

    class TargetType(models.TextChoices):
        USER = "USER", "Developer"
        POST = "POST", "Community post"
        COMMENT = "COMMENT", "Community comment"
        PROJECT = "PROJECT", "Project"
        MESSAGE = "MESSAGE", "Chat message"

    class Reason(models.TextChoices):
        HARASSMENT = "HARASSMENT", "Harassment"
        SPAM = "SPAM", "Spam"
        HATE = "HATE", "Hateful content"
        SCAM = "SCAM", "Scam or fraud"
        INAPPROPRIATE = "INAPPROPRIATE", "Inappropriate content"
        OTHER = "OTHER", "Other"
        MALWARE = "MALWARE", "Malware detection"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        IN_REVIEW = "IN_REVIEW", "In review"
        RESOLVED = "RESOLVED", "Resolved"
        DISMISSED = "DISMISSED", "Dismissed"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_moderation_reports",
        null=True,
        blank=True,
    )

    origin = models.CharField(
        max_length=10,
        choices=Origin.choices,
        default=Origin.USER,
        db_default=Origin.USER,
        db_index=True,
        editable=False,
    )

    target_type = models.CharField(
        max_length=20,
        choices=TargetType.choices,
    )

    target_id = models.PositiveBigIntegerField()

    reason = models.CharField(
        max_length=20,
        choices=Reason.choices,
    )

    description = models.TextField(
        max_length=2000,
        blank=True,
    )

    evidence_snapshot = models.TextField(
        blank=True,
        editable=False,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_moderation_reports",
    )

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    resolution_note = models.TextField(
        max_length=2000,
        blank=True,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

        constraints = [
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(
                            origin="USER",
                            reporter__isnull=False,
                        )
                        & ~models.Q(reason="MALWARE")
                    )
                    | models.Q(
                        origin="SYSTEM",
                        reporter__isnull=True,
                        reason="MALWARE",
                        target_type="USER",
                    )
                ),
                name="moderation_valid_report_origin",
            ),
        ]

        permissions = [
            ("review_reports", "Can review moderation reports"),
            ("manage_moderation", "Can perform moderation actions"),
            ("view_moderation_audit", "Can view moderation audit history"),
        ]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="moderation_report_queue_idx",
            ),
            models.Index(
                fields=["target_type", "target_id"],
                name="moderation_report_target_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.target_id is not None and self.target_id < 1:
            raise ValidationError({
                "target_id": "A valid target ID is required."
            })

        if self.origin == self.Origin.USER:

            if self.reporter_id is None:
                raise ValidationError({
                    "reporter": (
                        "User reports require a reporter."
                    )
                })

            if self.reason == self.Reason.MALWARE:
                raise ValidationError({
                    "reason": (
                        "Malware reports must be generated "
                        "by the security system."
                    )
                })

        elif self.origin == self.Origin.SYSTEM:

            if self.reporter_id is not None:
                raise ValidationError({
                    "reporter": (
                        "Automated reports cannot have "
                        "a human reporter."
                    )
                })

            if self.reason != self.Reason.MALWARE:
                raise ValidationError({
                    "reason": (
                        "Automated reports require "
                        "the malware detection reason."
                    )
                })

            if self.target_type != self.TargetType.USER:
                raise ValidationError({
                    "target_type": (
                        "Malware reports must target "
                        "the uploading account."
                    )
                })

        else:
            raise ValidationError({
                "origin": "Invalid report origin."
            })

        if (
            self.reporter_id is not None
            and self.reviewed_by_id == self.reporter_id
        ):
            raise ValidationError({
                "reviewed_by": "A reporter cannot review their own report."
            })

    def __str__(self):
        return f"Report #{self.pk} ({self.target_type})"


class ModerationAction(models.Model):
    class ActionType(models.TextChoices):
        HIDE_POST = "HIDE_POST", "Hide post"
        HIDE_COMMENT = "HIDE_COMMENT", "Hide comment"
        RESTRICT_ACCOUNT = "RESTRICT_ACCOUNT", "Restrict account"
        REMOVE_RESTRICTION = "REMOVE_RESTRICTION", "Remove restriction"
        WARNING = "WARNING", "Warning"

    report = models.ForeignKey(
        ModerationReport,
        on_delete=models.PROTECT,
        related_name="actions",
    )

    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="moderation_actions",
    )

    action_type = models.CharField(
        max_length=30,
        choices=ActionType.choices,
    )

    reason = models.TextField(max_length=2000)

    created_at = models.DateTimeField(
        default=timezone.now,
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.action_type} by {self.moderator_id}"


class AccountRestriction(models.Model):
    class RestrictionType(models.TextChoices):
        PLATFORM = "PLATFORM", "Platform suspension"
        COMMUNITY = "COMMUNITY", "Community restriction"
        CHAT = "CHAT", "Messaging restriction"
        PROJECTS = "PROJECTS", "Project restriction"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="moderation_restrictions",
    )

    restriction_type = models.CharField(
        max_length=20,
        choices=RestrictionType.choices,
    )

    reason = models.TextField(max_length=2000)

    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_moderation_restrictions",
    )

    issued_at = models.DateTimeField(
        default=timezone.now,
    )

    expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    revoked_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_moderation_restrictions",
    )

    class Meta:
        ordering = ["-issued_at", "-id"]
        indexes = [
            models.Index(
                fields=["user", "restriction_type"],
                name="moderation_restriction_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.expires_at
            and self.issued_at
            and self.expires_at <= self.issued_at
        ):
            raise ValidationError({
                "expires_at": "Expiry must be after issuance."
            })

    @property
    def is_currently_active(self):
        if self.revoked_at is not None:
            return False

        return (
            self.expires_at is None
            or self.expires_at > timezone.now()
        )

    def __str__(self):
        return f"{self.user_id}: {self.restriction_type}"


class ModerationAuditLog(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="moderation_audit_events",
        null=True,
        blank=True,
    )

    event_type = models.CharField(max_length=80)

    report = models.ForeignKey(
        ModerationReport,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_events",
    )

    details = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        actor = (
            self.actor_id
            if self.actor_id is not None
            else "SYSTEM"
        )

        return f"{self.event_type} by {actor}"
