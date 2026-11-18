
from django.urls import path

from . import views


app_name = "chat"


urlpatterns = [
    path(
        "",
        views.inbox,
        name="inbox",
    ),
    path(
        "start/<int:user_id>/",
        views.start_direct_chat,
        name="start",
    ),
    path(
        "direct/<int:conversation_id>/",
        views.direct_chat,
        name="direct",
    ),

    # Group conversations
    path(
        "groups/",
        views.group_list,
        name="group_list",
    ),
    path(
        "groups/create/",
        views.group_create,
        name="group_create",
    ),
    path(
        "groups/<int:conversation_id>/",
        views.group_detail,
        name="group_detail",
    ),
    path(
        "groups/<int:conversation_id>/members/add/",
        views.group_add_member,
        name="group_add_member",
    ),
    path(
        "groups/<int:conversation_id>/members/<int:user_id>/remove/",
        views.group_remove_member,
        name="group_remove_member",
    ),
]
