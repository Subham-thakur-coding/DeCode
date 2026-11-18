
from django.urls import path

from . import views


app_name = "connections"


urlpatterns = [
    path(
        "",
        views.connection_dashboard,
        name="dashboard",
    ),
    path(
        "send/<slug:username>/",
        views.send_request_view,
        name="send",
    ),
    path(
        "accept/<int:pk>/",
        views.accept_request_view,
        name="accept",
    ),
    path(
        "reject/<int:pk>/",
        views.reject_request_view,
        name="reject",
    ),
    path(
        "cancel/<int:pk>/",
        views.cancel_request_view,
        name="cancel",
    ),
    path(
        "remove/<int:pk>/",
        views.remove_connection_view,
        name="remove",
    ),
]
