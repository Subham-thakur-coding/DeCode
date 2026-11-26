from django.urls import path

from . import floating_views


urlpatterns = [
    path(
        "floating/conversations/",
        floating_views.floating_conversations,
        name="floating_conversations",
    ),
]


urlpatterns += [
    path(
        "floating/conversations/<int:conversation_id>/panel/",
        floating_views.floating_panel,
        name="floating_panel",
    ),
]
