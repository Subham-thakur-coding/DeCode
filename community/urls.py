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


urlpatterns += [
    path(
        "photos/<int:photo_id>/preview/",
        views.photo_preview,
        name="photo_preview",
    ),
]


from . import comment_api

urlpatterns += [
    path(
        "comments/<int:comment_id>/like/",
        comment_api.comment_like,
        name="comment_like",
    ),
    path(
        "posts/<int:post_id>/comments/gif/",
        comment_api.gif_comment,
        name="gif_comment",
    ),
]

from . import klipy_api

urlpatterns += [
    path(
        "gifs/search/",
        klipy_api.gif_search,
        name="gif_search",
    ),
]
