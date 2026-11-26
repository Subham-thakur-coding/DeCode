from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .api_views import api_response, authenticated_api
from .views import get_direct_conversation_items


@require_GET
@never_cache
@authenticated_api
def floating_conversations(request):
    """Return existing authorized direct conversations.

    This endpoint is read-only. Conversation access and
    message writes continue to use the shared chat services.
    """
    items = get_direct_conversation_items(request.user)

    conversations = []

    for item in items[:50]:
        conversation = item["conversation"]
        other_user = item["other_user"]

        name = (
            other_user.full_name
            or other_user.email
        ).strip()

        conversations.append({
            "id": conversation.pk,
            "name": name,
            "url": reverse(
                "chat:direct",
                kwargs={
                    "conversation_id": conversation.pk,
                },
            ),
        })

    return api_response({
        "success": True,
        "conversations": conversations,
        "has_more": len(items) > 50,
        "inbox_url": reverse("chat:inbox"),
    })


from django.http import Http404
from django.shortcuts import render

from .models import Conversation
from .services import can_access_conversation
from .views import get_recent_messages, get_message_hydration


@require_GET
@never_cache
@authenticated_api
def floating_panel(request, conversation_id):
    """Render an authorized direct-chat panel."""

    conversation = (
        Conversation.objects.select_related(
            "user_low",
            "user_high",
            "user_low__developer_profile",
            "user_high__developer_profile",
        )
        .filter(
            pk=conversation_id,
            conversation_type=Conversation.Type.DIRECT,
        )
        .first()
    )

    if (
        conversation is None
        or not can_access_conversation(
            conversation,
            request.user,
        )
    ):
        return api_response(
            {
                "success": False,
                "error": "Conversation not found.",
            },
            status=404,
        )

    other_user = (
        conversation.user_high
        if conversation.user_low_id == request.user.pk
        else conversation.user_low
    )

    chat_messages = get_recent_messages(
        conversation
    )

    response = render(
        request,
        "chat/floating_panel.html",
        {
            "conversation": conversation,
            "other_user": other_user,
            "chat_messages": chat_messages,
            "message_hydration": get_message_hydration(
                chat_messages
            ),
        },
    )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response
