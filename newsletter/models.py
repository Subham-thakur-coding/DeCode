
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.validators import validate_email
from django.db import models
from django.utils import timezone


class NewsletterSubscriber(models.Model):
    """
    Stores newsletter subscriptions for the NetVibe ecosystem.

    A subscriber must verify their email address before
    becoming eligible to receive newsletter messages.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending verification"
        ACTIVE = "ACTIVE", "Active"
        UNSUBSCRIBED = "UNSUBSCRIBED", "Unsubscribed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    email = models.EmailField(
        max_length=254,
        unique=True,
        db_index=True,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    verification_token = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
    )

    verification_token_created_at = models.DateTimeField(
        default=timezone.now,
    )

    unsubscribe_token = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    verified_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    unsubscribed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]

        verbose_name = "Newsletter subscriber"
        verbose_name_plural = "Newsletter subscribers"

        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="newsletter_status_idx",
            ),
        ]

    def __str__(self):
        return self.email

    @staticmethod
    def normalize_email(value):
        if not value:
            return value

        return value.strip().lower()

    def clean_fields(self, exclude=None):
        self.email = self.normalize_email(self.email)
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()

        if self.email:
            self.email = self.normalize_email(self.email)
            validate_email(self.email)

    def save(self, *args, **kwargs):
        self.email = self.normalize_email(self.email)
        super().save(*args, **kwargs)

    @property
    def is_verified(self):
        return (
            self.status == self.Status.ACTIVE
            and self.verified_at is not None
        )

    @property
    def verification_token_expires_at(self):
        """
        Return the expiration timestamp for the current
        verification token.
        """
        timeout = getattr(
            settings,
            "NEWSLETTER_VERIFICATION_TIMEOUT",
            86400,
        )

        return (
            self.verification_token_created_at
            + timedelta(seconds=timeout)
        )

    @property
    def is_verification_token_valid(self):
        """
        Only pending subscriptions with unexpired tokens
        can complete email verification.
        """
        return (
            self.status == self.Status.PENDING
            and self.verification_token_created_at is not None
            and timezone.now() < self.verification_token_expires_at
        )

    def activate(self):
        """
        Activate a subscription after email verification.

        The verification service must check the submitted
        token and its expiry before calling this method.
        """
        self.status = self.Status.ACTIVE
        self.verified_at = timezone.now()
        self.unsubscribed_at = None

        self.verification_token = uuid.uuid4()
        self.verification_token_created_at = timezone.now()

        self.save(
            update_fields=[
                "status",
                "verified_at",
                "unsubscribed_at",
                "verification_token",
                "verification_token_created_at",
                "updated_at",
            ]
        )

    def unsubscribe(self):
        """
        Disable newsletter delivery.
        """
        self.status = self.Status.UNSUBSCRIBED
        self.unsubscribed_at = timezone.now()

        self.unsubscribe_token = uuid.uuid4()

        self.save(
            update_fields=[
                "status",
                "unsubscribed_at",
                "unsubscribe_token",
                "updated_at",
            ]
        )

    def restart_verification(self):
        """
        Begin a fresh email verification process.
        """
        self.status = self.Status.PENDING
        self.verified_at = None
        self.unsubscribed_at = None

        self.verification_token = uuid.uuid4()
        self.verification_token_created_at = timezone.now()
        self.unsubscribe_token = uuid.uuid4()

        self.save(
            update_fields=[
                "status",
                "verified_at",
                "unsubscribed_at",
                "verification_token",
                "verification_token_created_at",
                "unsubscribe_token",
                "updated_at",
            ]
        )


class NewsletterEmailOutbox(models.Model):
    """
    Persistent queue for newsletter-related email jobs.

    This model stores delivery metadata rather than
    rendered email bodies or verification URLs.

    A future worker will construct messages from
    the current subscriber state.

    The idempotency key prevents duplicate jobs
    for the same logical email event.
    """

    class Kind(models.TextChoices):
        VERIFICATION = (
            "VERIFICATION",
            "Email verification",
        )
        WELCOME = (
            "WELCOME",
            "Welcome email",
        )

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    subscriber = models.ForeignKey(
        NewsletterSubscriber,
        on_delete=models.CASCADE,
        related_name="email_jobs",
    )

    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    idempotency_key = models.CharField(
        max_length=128,
        unique=True,
    )

    attempts = models.PositiveIntegerField(
        default=0,
    )

    max_attempts = models.PositiveIntegerField(
        default=5,
    )

    next_attempt_at = models.DateTimeField(
        default=timezone.now,
    )

    locked_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    lock_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    failed_at = models.DateTimeField(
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
        ordering = ["created_at"]

        verbose_name = "Newsletter email job"
        verbose_name_plural = "Newsletter email jobs"

        indexes = [
            models.Index(
                fields=[
                    "status",
                    "next_attempt_at",
                ],
                name="newsletter_outbox_due_idx",
            ),
            models.Index(
                fields=[
                    "subscriber",
                    "kind",
                ],
                name="newsletter_outbox_sub_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    attempts__lte=models.F("max_attempts")
                ),
                name="newsletter_outbox_attempts_ck",
            ),
        ]

    def __str__(self):
        return (
            f"{self.kind} job "
            f"{self.pk} ({self.status})"
        )

    @property
    def is_due(self):
        """
        A pending job is eligible for processing
        when its scheduled time has arrived.
        """
        return (
            self.status == self.Status.PENDING
            and self.attempts < self.max_attempts
            and self.next_attempt_at <= timezone.now()
        )

    @property
    def is_terminal(self):
        """
        Sent and failed jobs are terminal states.
        """
        return self.status in {
            self.Status.SENT,
            self.Status.FAILED,
        }
