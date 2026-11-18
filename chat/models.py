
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
    )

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

        if not self.body or not self.body.strip():
            raise ValidationError(
                "A message cannot be empty."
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
