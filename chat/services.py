
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from connections.models import Connection

from .models import (
    Conversation,
    ConversationMember,
    Message,
)


User = get_user_model()


def require_active_user(user):
    if (
        not user
        or not user.is_authenticated
        or not user.pk
        or not User.objects.filter(
            pk=user.pk,
            is_active=True,
        ).exists()
    ):
        raise ValidationError(
            "An active account is required."
        )


def require_accepted_connection(user_a, user_b):
    require_active_user(user_a)
    require_active_user(user_b)

    if user_a.pk == user_b.pk:
        raise ValidationError(
            "You cannot message yourself."
        )

    low, high = sorted(
        [user_a.pk, user_b.pk]
    )

    if not Connection.objects.filter(
        user_low_id=low,
        user_high_id=high,
        status=Connection.Status.ACCEPTED,
    ).exists():
        raise ValidationError(
            "An accepted developer connection is required."
        )


def get_or_create_direct_conversation(user_a, user_b):
    require_accepted_connection(user_a, user_b)

    low, high = sorted(
        [user_a.pk, user_b.pk]
    )

    try:
        with transaction.atomic():
            conversation, created = (
                Conversation.objects.get_or_create(
                    conversation_type=Conversation.Type.DIRECT,
                    user_low_id=low,
                    user_high_id=high,
                    defaults={
                        "created_by": user_a,
                    },
                )
            )

            # Recheck inside the transaction.
            require_accepted_connection(user_a, user_b)

            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user_id=low,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )

            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user_id=high,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )

            return conversation, created

    except IntegrityError:
        raise ValidationError(
            "Could not create the conversation. Please retry."
        )


def create_group_conversation(
    creator,
    title,
    invited_users=None,
):
    require_active_user(creator)

    title = (title or "").strip()

    if not title:
        raise ValidationError(
            "A group name is required."
        )

    if len(title) > 120:
        raise ValidationError(
            "Group names cannot exceed 120 characters."
        )

    invited_users = list(invited_users or [])

    unique_users = {}

    for user in invited_users:
        require_active_user(user)

        if user.pk == creator.pk:
            continue

        require_accepted_connection(
            creator,
            user,
        )

        unique_users[user.pk] = user

    with transaction.atomic():
        conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title=title,
            created_by=creator,
        )

        ConversationMember.objects.create(
            conversation=conversation,
            user=creator,
            role=ConversationMember.Role.OWNER,
        )

        for user in unique_users.values():
            ConversationMember.objects.create(
                conversation=conversation,
                user=user,
                role=ConversationMember.Role.MEMBER,
            )

        return conversation


def require_group_owner(conversation, user):
    require_active_user(user)

    if conversation.conversation_type != Conversation.Type.GROUP:
        raise ValidationError(
            "This is not a group conversation."
        )

    if not ConversationMember.objects.filter(
        conversation=conversation,
        user=user,
        role=ConversationMember.Role.OWNER,
    ).exists():
        raise ValidationError(
            "Only the group owner can manage members."
        )


def add_group_member(conversation, owner, new_member):
    require_group_owner(conversation, owner)

    require_accepted_connection(
        owner,
        new_member,
    )

    with transaction.atomic():
        conversation = Conversation.objects.select_for_update().get(
            pk=conversation.pk,
        )

        require_group_owner(conversation, owner)

        membership, created = (
            ConversationMember.objects.get_or_create(
                conversation=conversation,
                user=new_member,
                defaults={
                    "role": ConversationMember.Role.MEMBER,
                },
            )
        )

        return membership, created


def remove_group_member(conversation, owner, member):
    require_group_owner(conversation, owner)

    if owner.pk == member.pk:
        raise ValidationError(
            "The group owner cannot remove themselves."
        )

    with transaction.atomic():
        conversation = Conversation.objects.select_for_update().get(
            pk=conversation.pk,
        )

        require_group_owner(conversation, owner)

        deleted_count, _ = ConversationMember.objects.filter(
            conversation=conversation,
            user=member,
            role=ConversationMember.Role.MEMBER,
        ).delete()

        return deleted_count > 0


def can_access_conversation(conversation, user):
    if (
        not user
        or not user.is_authenticated
        or not user.pk
        or not user.is_active
    ):
        return False

    if not User.objects.filter(
        pk=user.pk,
        is_active=True,
    ).exists():
        return False

    if not ConversationMember.objects.filter(
        conversation=conversation,
        user_id=user.pk,
    ).exists():
        return False

    if conversation.conversation_type == Conversation.Type.GROUP:
        return True

    if conversation.conversation_type != Conversation.Type.DIRECT:
        return False

    if user.pk not in (
        conversation.user_low_id,
        conversation.user_high_id,
    ):
        return False

    return Connection.objects.filter(
        user_low_id=conversation.user_low_id,
        user_high_id=conversation.user_high_id,
        status=Connection.Status.ACCEPTED,
        user_low__is_active=True,
        user_high__is_active=True,
    ).exists()


def send_message(conversation, sender, body):
    body = (body or "").strip()

    if not body:
        raise ValidationError(
            "A message cannot be empty."
        )

    if len(body) > 5000:
        raise ValidationError(
            "Messages cannot exceed 5000 characters."
        )

    with transaction.atomic():
        conversation = Conversation.objects.select_for_update().get(
            pk=conversation.pk,
        )

        if not can_access_conversation(conversation, sender):
            raise ValidationError(
                "You do not have permission to send messages here."
            )

        message = Message.objects.create(
            conversation=conversation,
            sender=sender,
            body=body,
        )

        Conversation.objects.filter(
            pk=conversation.pk,
        ).update(
            updated_at=timezone.now(),
        )

        return message
