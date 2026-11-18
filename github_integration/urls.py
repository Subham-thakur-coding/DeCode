
from django.urls import path

from . import views


app_name = "github_integration"

urlpatterns = [
    path(
        "",
        views.github_dashboard,
        name="dashboard",
    ),
    path(
        "repository/<str:repository>/",
        views.repository_details,
        name="repository_details",
    ),
]
