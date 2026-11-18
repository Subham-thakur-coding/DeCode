
from django.urls import path

from . import views


app_name = "community"

urlpatterns = [
    path("", views.community_feed, name="feed"),
    path("create/", views.create_post, name="create"),

    path("posts/<int:pk>/", views.post_detail, name="detail"),
    path("posts/<int:pk>/edit/", views.edit_post, name="edit"),
    path("posts/<int:pk>/delete/", views.delete_post, name="delete"),

    path(
        "posts/<int:pk>/like/",
        views.toggle_post_like,
        name="toggle_like",
    ),

    path(
        "posts/<int:pk>/comments/",
        views.create_comment,
        name="create_comment",
    ),

    path(
        "posts/<int:pk>/comments/<int:comment_id>/delete/",
        views.delete_comment,
        name="delete_comment",
    ),
]
