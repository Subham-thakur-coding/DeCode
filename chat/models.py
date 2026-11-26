
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Conversation(models.Model):

    class Type(models.TextChoices):
        DIRECT = "DIRECT", "Direct message"
        GROUP = "GROUP", "Group chat"

    conversation_type = models.CharField(
        max_length=10,
        choices=Type.choices,
    )

    title = models.CharField(
        max_length=120,
        blank=True,
        default="",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_chat_conversations",
    )

    # Direct conversations use an ordered user pair.
    # Group conversations leave these fields empty.
    user_low = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
    )

    user_high = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        conversation_type="DIRECT",
                        user_low__isnull=False,
                        user_high__isnull=False,
                    )
                    |
                    Q(
                        conversation_type="GROUP",
                        user_low__isnull=True,
                        user_high__isnull=True,
                    )
                ),
                name="chat_valid_conversation_type",
            ),
            models.CheckConstraint(
                condition=(
                    Q(user_low__isnull=True)
                    |
                    Q(user_high__isnull=True)
                    |
                    Q(user_low__lt=F("user_high"))
                ),
                name="chat_ordered_direct_pair",
            ),
            models.UniqueConstraint(
                fields=["user_low", "user_high"],
                condition=Q(conversation_type="DIRECT"),
                name="chat_unique_direct_pair",
            ),
        ]

    def clean(self):
        super().clean()

        if self.conversation_type == self.Type.DIRECT:
            if not self.user_low_id or not self.user_high_id:
                raise ValidationError(
                    "Direct conversations require two users."
                )

            if self.user_low_id >= self.user_high_id:
                raise ValidationError(
                    "Direct conversation users must be ordered."
                )

            if self.title:
                raise ValidationError(
                    "Direct conversations cannot have a title."
                )

            if self.created_by_id not in (
                self.user_low_id,
                self.user_high_id,
            ):
                raise ValidationError(
                    "The creator must participate in the direct conversation."
                )

        elif self.conversation_type == self.Type.GROUP:
            if self.user_low_id or self.user_high_id:
                raise ValidationError(
                    "Group conversations cannot have a direct user pair."
                )

            if not self.title.strip():
                raise ValidationError(
                    "Group conversations require a title."
                )

        else:
            raise ValidationError(
                "Invalid conversation type."
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        if self.conversation_type == self.Type.GROUP:
            return self.title

        return f"Direct conversation #{self.pk}"


class ConversationMember(models.Model):

    class Role(models.TextChoices):
        OWNER = "OWNER", "Owner"
        MEMBER = "MEMBER", "Member"

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_memberships",
    )

    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.MEMBER,
    )

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at", "pk"]

        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "user"],
                name="chat_unique_conversation_member",
            ),
        ]

    def clean(self):
        super().clean()

        if not self.conversation_id or not self.user_id:
            return

        conversation = self.conversation

        if conversation.conversation_type == Conversation.Type.DIRECT:
            if self.user_id not in (
                conversation.user_low_id,
                conversation.user_high_id,
            ):
                raise ValidationError(
                    "This user is not part of the direct conversation."
                )

            if self.role != self.Role.MEMBER:
                raise ValidationError(
                    "Direct conversations cannot have owners."
                )

        elif self.role == self.Role.OWNER:
            if self.user_id != conversation.created_by_id:
                raise ValidationError(
                    "Only the group creator can be its owner."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.user_id} in conversation "
            f"{self.conversation_id}"
        )


class Message(models.Model):

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_chat_messages",
    )

    body = models.TextField(
        max_length=5000,
        blank=True,
        default="",
    )

    reply_to = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        related_name="replies",
        null=True,
        blank=True,
    )

    edited_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    deleted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    has_attachment = models.BooleanField(
        default=False,
        editable=False,
    )

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    @property
    def is_edited(self):
        return self.edited_at is not None


    # Optional for backward compatibility with existing messages.
    # A UUID generated by the browser identifies one send attempt
    # across retries and reconnects.
    client_message_id = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

        indexes = [
            models.Index(
                fields=["conversation", "created_at"],
                name="chat_message_history_idx",
            ),
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "conversation",
                    "sender",
                    "client_message_id",
                ],
                condition=Q(client_message_id__isnull=False),
                name="chat_unique_client_message_id",
            ),
        ]

    def clean(self):
        super().clean()

        if self.deleted_at is not None:
            if self.body or self.has_attachment:
                raise ValidationError(
                    "Deleted messages cannot contain active content."
                )

        elif not self.body.strip() and not self.has_attachment:
            raise ValidationError(
                "A message cannot be empty."
            )

        if self.reply_to_id:
            if self.pk and self.reply_to_id == self.pk:
                raise ValidationError(
                    "A message cannot reply to itself."
                )

            if not Message.objects.filter(
                pk=self.reply_to_id,
                conversation_id=self.conversation_id,
            ).exists():
                raise ValidationError(
                    "Replies must belong to the same conversation."
                )


        if not self.sender_id or not self.conversation_id:
            return

        if not self.sender.is_active:
            raise ValidationError(
                "Inactive users cannot send messages."
            )

        if not ConversationMember.objects.filter(
            conversation_id=self.conversation_id,
            user_id=self.sender_id,
        ).exists():
            raise ValidationError(
                "The sender is not a conversation member."
            )

        conversation = self.conversation

        if conversation.conversation_type == Conversation.Type.DIRECT:
            from connections.models import Connection

            if not Connection.objects.filter(
                user_low_id=conversation.user_low_id,
                user_high_id=conversation.user_high_id,
                status=Connection.Status.ACCEPTED,
                user_low__is_active=True,
                user_high__is_active=True,
            ).exists():
                raise ValidationError(
                    "Direct messaging requires an accepted connection."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Message #{self.pk} by user {self.sender_id}"



class MessageAttachment(models.Model):

    message = models.ForeignKey(
        Message,
        on_delete=models.PROTECT,
        related_name="attachments",
    )

    reservation = models.OneToOneField(
        "media_security.MediaReservation",
        on_delete=models.PROTECT,
        related_name="chat_attachment",
    )

    filename = models.CharField(
        max_length=150,
    )

    content_type = models.CharField(
        max_length=100,
    )

    size = models.PositiveBigIntegerField()

    sha256 = models.CharField(
        max_length=64,
    )

    is_image = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    deleted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["created_at", "pk"]

        constraints = [
            models.CheckConstraint(
                condition=Q(
                    size__gt=0,
                    size__lte=5_000_000,
                ),
                name="chat_attachment_valid_size",
            ),
        ]

    def clean(self):
        super().clean()

        from media_security.models import MediaReservation
        from media_security.validators import normalize_filename
        import re

        if not self.message_id or not self.reservation_id:
            return

        reservation = self.reservation
        message = self.message

        if reservation.scope != MediaReservation.Scope.CHAT:
            raise ValidationError(
                "Invalid attachment storage scope."
            )

        if reservation.owner_id != message.sender_id:
            raise ValidationError(
                "Attachment ownership does not match the sender."
            )

        if reservation.size != self.size:
            raise ValidationError(
                "Attachment size does not match its reservation."
            )

        if not re.fullmatch(
            r"[0-9a-f]{64}",
            self.sha256 or "",
        ):
            raise ValidationError(
                "Invalid attachment integrity hash."
            )

        try:
            normalized = normalize_filename(self.filename)
        except Exception as exc:
            raise ValidationError(
                "Invalid attachment filename."
            ) from exc

        if normalized != self.filename:
            raise ValidationError(
                "Attachment filename must be normalized."
            )

        allowed_types = {
            "image/webp": (".webp", True),
            "application/pdf": (".pdf", False),
            "text/plain": (".txt", False),
        }

        expected = allowed_types.get(self.content_type)

        if expected is None:
            raise ValidationError(
                "Unsupported attachment content type."
            )

        extension, expected_image = expected

        if (
            not reservation.object_key.endswith(extension)
            or not self.filename.lower().endswith(extension)
            or self.is_image != expected_image
        ):
            raise ValidationError(
                "Attachment metadata is inconsistent."
            )

        if self.deleted_at is None:

            if message.deleted_at is not None:
                raise ValidationError(
                    "Deleted messages cannot receive attachments."
                )

            if not message.has_attachment:
                raise ValidationError(
                    "Message is not configured for attachments."
                )

            if reservation.state != MediaReservation.State.STORED:
                raise ValidationError(
                    "Attachment storage is not ready."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Chat attachment #{self.pk}"
