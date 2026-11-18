
from django.urls import path

from . import consumers


websocket_urlpatterns = [
    path(
        "ws/chat/direct/<int:conversation_id>/",
        consumers.DirectChatConsumer.as_asgi(),
        name="ws_chat_direct",
    ),
    path(
        "ws/chat/groups/<int:conversation_id>/",
        consumers.GroupChatConsumer.as_asgi(),
        name="ws_chat_group",
    ),
]
