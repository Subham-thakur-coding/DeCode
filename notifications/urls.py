
from django.urls import path

from . import views


app_name = "notifications"


urlpatterns = [
    path(
        "",
        views.notification_center,
        name="center",
    ),
    path(
        "<int:notification_id>/read/",
        views.notification_mark_read,
        name="mark_read",
    ),
    path(
        "read-all/",
        views.notification_mark_all_read,
        name="mark_all_read",
    ),
]
