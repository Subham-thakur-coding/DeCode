
from django.urls import path

from . import views
from .avatar_views import developer_avatar


app_name = "profiles"


urlpatterns = [
    path(
        "",
        views.developer_directory,
        name="directory",
    ),
    path(
        "me/",
        views.my_profile,
        name="me",
    ),
    path(
        "edit/",
        views.edit_profile,
        name="edit",
    ),
    path(
        "avatar/<slug:username>/",
        developer_avatar,
        name="avatar_file",
    ),
    path(
        "<slug:username>/",
        views.profile_detail,
        name="detail",
    ),
]
