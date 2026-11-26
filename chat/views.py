from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from connections.models import Connection

from .models import Conversation, ConversationMember, Message
from .services import (
    add_group_member,
    can_access_conversation,
    create_group_conversation,
    get_or_create_direct_conversation,
    remove_group_member,
)


User = get_user_model()


def get_direct_conversation_items(user):
    """List accessible direct chats without per-conversation SQL queries.

    Preserve the checks in can_access_conversation(): active user,
    conversation membership, ordered direct participants, and an accepted
    connection between two active users. This is a read-only inbox query;
    the shared authorization service remains the authority for chat actions.
    """
    if (
        not user
        or not user.is_authenticated
        or not user.pk
        or not user.is_active
    ):
        return []

    # The shared permission function checks current database state rather
    # than trusting only the possibly stale user instance.
    if not User.objects.filter(pk=user.pk, is_active=True).exists():
        return []

    membership = ConversationMember.objects.filter(
        conversation_id=OuterRef("pk"),
        user_id=user.pk,
    )
    accepted_connection = Connection.objects.filter(
        user_low_id=OuterRef("user_low_id"),
        user_high_id=OuterRef("user_high_id"),
        status=Connection.Status.ACCEPTED,
        user_low__is_active=True,
        user_high__is_active=True,
    )
    latest_message_pk = (
        Message.objects.filter(conversation_id=OuterRef("pk"))
        .order_by("-created_at", "-pk")
        .values("pk")[:1]
    )

    conversations = list(
        Conversation.objects.filter(
            conversation_type=Conversation.Type.DIRECT,
        )
        .filter(Q(user_low=user) | Q(user_high=user))
        .annotate(
            _inbox_has_membership=Exists(membership),
            _inbox_has_connection=Exists(accepted_connection),
            _inbox_latest_message_pk=Subquery(latest_message_pk),
        )
        .filter(
            _inbox_has_membership=True,
            _inbox_has_connection=True,
        )
        .select_related(
            "user_low",
            "user_high",
            "user_low__developer_profile",
            "user_high__developer_profile",
        )
        .order_by("-updated_at")
    )

    message_ids = {
        conversation._inbox_latest_message_pk
        for conversation in conversations
        if conversation._inbox_latest_message_pk is not None
    }
    messages_by_id = Message.objects.in_bulk(message_ids) if message_ids else {}

    items = []
    for conversation in conversations:
        other_user = (
            conversation.user_high
            if conversation.user_low_id == user.pk
            else conversation.user_low
        )
        items.append({
            "conversation": conversation,
            "other_user": other_user,
            "latest_message": messages_by_id.get(
                conversation._inbox_latest_message_pk
            ),
        })

    return items


def get_connected_developers(user):
    connections = (
        Connection.objects.filter(
            Q(sender=user) | Q(receiver=user),
            status=Connection.Status.ACCEPTED,
        )
        .select_related("sender", "receiver")
    )

    connected_ids = set()

    for connection in connections:
        other_id = (
            connection.receiver_id
            if connection.sender_id == user.pk
            else connection.sender_id
        )
        connected_ids.add(other_id)

    return (
        User.objects.filter(
            pk__in=connected_ids,
            is_active=True,
        )
        .select_related("developer_profile")
        .order_by("first_name", "email")
    )


def get_group_conversation_items(user):
    return (
        Conversation.objects.filter(
            conversation_type=Conversation.Type.GROUP,
            memberships__user=user,
        )
        .select_related("created_by")
        .distinct()
        .order_by("-updated_at")
    )



# DECODE v1.2.0 unified conversation list
def get_unified_conversation_items(user, direct_items, groups):
    """Combine authorized conversations without per-row message queries."""
    groups = list(groups)

    group_ids = [group.pk for group in groups]

    latest_group_messages = {}

    if group_ids:
        latest_pk = (
            Message.objects.filter(
                conversation_id=OuterRef("pk")
            )
            .order_by("-created_at", "-pk")
            .values("pk")[:1]
        )

        latest_ids = (
            Conversation.objects.filter(pk__in=group_ids)
            .annotate(_latest_pk=Subquery(latest_pk))
            .exclude(_latest_pk__isnull=True)
            .values_list("_latest_pk", flat=True)
        )

        latest_group_messages = {
            message.conversation_id: message
            for message in Message.objects.filter(
                pk__in=latest_ids
            )
        }

    items = []

    for item in direct_items:
        items.append({
            "kind": "direct",
            "conversation": item["conversation"],
            "other_user": item["other_user"],
            "latest_message": item["latest_message"],
        })

    for group in groups:
        items.append({
            "kind": "group",
            "conversation": group,
            "other_user": None,
            "latest_message": latest_group_messages.get(group.pk),
        })

    items.sort(
        key=lambda item: (
            item["conversation"].updated_at,
            item["conversation"].pk,
        ),
        reverse=True,
    )

    return items


def get_chat_navigation_context(user):
    direct_items = get_direct_conversation_items(user)
    groups = list(get_group_conversation_items(user))

    return {
        "conversation_items": direct_items,
        "group_conversations": groups,
        "unified_conversations": get_unified_conversation_items(
            user,
            direct_items,
            groups,
        ),
    }


def get_message_hydration(messages):
    from django.db.models import Prefetch
    from django.db.models import prefetch_related_objects
    from .models import MessageAttachment
    from .api_views import serialize_message

    prefetch_related_objects(
        messages,
        Prefetch(
            "attachments",
            queryset=MessageAttachment.objects.filter(
                deleted_at__isnull=True,
                reservation__state="STORED",
            ).order_by("pk"),
            to_attr="_decode_active_attachments",
        ),
    )

    return [
        serialize_message(message)
        for message in messages
    ]


def get_recent_messages(conversation):
    recent_messages = list(
        Message.objects.filter(conversation=conversation)
        .select_related("sender", "sender__developer_profile")
        .order_by("-created_at", "-pk")[:100]
    )
    recent_messages.reverse()
    return recent_messages


def notify_group_membership_changed(conversation_id):
    channel_layer = get_channel_layer()

    if channel_layer is None:
        return

    async_to_sync(channel_layer.group_send)(
        f"decode_group_{conversation_id}",
        {
            "type": "chat.membership_changed",
        },
    )


@login_required
def inbox(request):
    if not request.user.is_active:
        return HttpResponseForbidden(
            "Your account is inactive."
        )

    return render(
        request,
        "chat/inbox.html",
        {
            **get_chat_navigation_context(request.user),
            "connected_developers": get_connected_developers(
                request.user
            ),
        },
    )


@login_required
@require_POST
def start_direct_chat(request, user_id):
    other_user = get_object_or_404(
        User,
        pk=user_id,
        is_active=True,
    )

    try:
        conversation, created = get_or_create_direct_conversation(
            request.user,
            other_user,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("chat:inbox")

    return redirect(
        "chat:direct",
        conversation_id=conversation.pk,
    )


@login_required
def direct_chat(request, conversation_id):
    conversation = get_object_or_404(
        Conversation.objects.select_related(
            "user_low",
            "user_high",
            "user_low__developer_profile",
            "user_high__developer_profile",
        ),
        pk=conversation_id,
        conversation_type=Conversation.Type.DIRECT,
    )

    if not can_access_conversation(conversation, request.user):
        raise Http404("Conversation not found.")

    other_user = (
        conversation.user_high
        if conversation.user_low_id == request.user.pk
        else conversation.user_low
    )

    chat_messages = get_recent_messages(conversation)

    return render(
        request,
        "chat/direct.html",
        {
            "conversation": conversation,
            "other_user": other_user,
            "chat_messages": chat_messages,
            "message_hydration": get_message_hydration(chat_messages),
            **get_chat_navigation_context(request.user),
        },
    )


@login_required
def group_list(request):
    if not request.user.is_active:
        return HttpResponseForbidden(
            "Your account is inactive."
        )

    return render(
        request,
        "chat/group_list.html",
        {
            "group_conversations": get_group_conversation_items(
                request.user
            ),
        },
    )


@login_required
def group_create(request):
    if not request.user.is_active:
        return HttpResponseForbidden(
            "Your account is inactive."
        )

    connected_developers = list(
        get_connected_developers(request.user)
    )
    eligible_ids = {user.pk for user in connected_developers}

    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        raw_ids = request.POST.getlist("members")

        try:
            selected_ids = {int(value) for value in raw_ids}
        except (ValueError, TypeError):
            messages.error(
                request,
                "Invalid developer selection.",
            )
        else:
            if not selected_ids.issubset(eligible_ids):
                messages.error(
                    request,
                    "You can only invite your accepted connections.",
                )
            else:
                invited_users = [
                    developer
                    for developer in connected_developers
                    if developer.pk in selected_ids
                ]

                try:
                    conversation = create_group_conversation(
                        creator=request.user,
                        title=title,
                        invited_users=invited_users,
                    )
                except ValidationError as exc:
                    messages.error(
                        request,
                        " ".join(exc.messages),
                    )
                else:
                    messages.success(
                        request,
                        "Your group has been created.",
                    )
                    return redirect(
                        "chat:group_detail",
                        conversation_id=conversation.pk,
                    )

    return render(
        request,
        "chat/group_create.html",
        {
            "connected_developers": connected_developers,
        },
    )


@login_required
def group_detail(request, conversation_id):
    conversation = get_object_or_404(
        Conversation.objects.select_related("created_by"),
        pk=conversation_id,
        conversation_type=Conversation.Type.GROUP,
    )

    if not can_access_conversation(conversation, request.user):
        raise Http404("Group not found.")

    memberships = list(
        ConversationMember.objects.filter(
            conversation=conversation,
        )
        .select_related("user", "user__developer_profile")
        .order_by("role", "joined_at")
    )

    is_owner = any(
        membership.user_id == request.user.pk
        and membership.role == ConversationMember.Role.OWNER
        for membership in memberships
    )

    available_invites = []

    if is_owner:
        member_ids = {
            membership.user_id for membership in memberships
        }

        available_invites = [
            developer
            for developer in get_connected_developers(request.user)
            if developer.pk not in member_ids
        ]

    chat_messages = get_recent_messages(conversation)

    return render(
        request,
        "chat/group_detail.html",
        {
            "conversation": conversation,
            "chat_messages": chat_messages,
            "message_hydration": get_message_hydration(chat_messages),
            **get_chat_navigation_context(request.user),
            "memberships": memberships,
            "is_owner": is_owner,
            "available_invites": available_invites,
        },
    )


@login_required
@require_POST
def group_add_member(request, conversation_id):
    conversation = get_object_or_404(
        Conversation,
        pk=conversation_id,
        conversation_type=Conversation.Type.GROUP,
    )

    try:
        user_id = int(request.POST.get("user_id", ""))
    except (ValueError, TypeError):
        messages.error(request, "Invalid developer.")
        return redirect("chat:group_list")

    developer = get_object_or_404(
        User,
        pk=user_id,
        is_active=True,
    )

    try:
        membership, created = add_group_member(
            conversation,
            request.user,
            developer,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        if created:
            messages.success(request, "Developer added to the group.")
        else:
            messages.info(request, "Developer is already a member.")

    if can_access_conversation(conversation, request.user):
        return redirect(
            "chat:group_detail",
            conversation_id=conversation.pk,
        )

    return redirect("chat:group_list")


@login_required
@require_POST
def group_remove_member(request, conversation_id, user_id):
    conversation = get_object_or_404(
        Conversation,
        pk=conversation_id,
        conversation_type=Conversation.Type.GROUP,
    )

    developer = get_object_or_404(User, pk=user_id)

    try:
        with transaction.atomic():
            removed = remove_group_member(
                conversation,
                request.user,
                developer,
            )

            if removed:
                transaction.on_commit(
                    lambda group_id=conversation.pk: (
                        notify_group_membership_changed(group_id)
                    )
                )

    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        if removed:
            messages.success(
                request,
                "Developer removed from the group.",
            )
        else:
            messages.info(
                request,
                "Developer is not a group member.",
            )

    if can_access_conversation(conversation, request.user):
        return redirect(
            "chat:group_detail",
            conversation_id=conversation.pk,
        )

    return redirect("chat:group_list")
