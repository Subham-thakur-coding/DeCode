from django.urls import path
from . import views

app_name = "profiles"

urlpatterns = [
    path("", views.developer_directory, name="directory"),
    path("me/", views.my_profile, name="me"),
    path("edit/", views.edit_profile, name="edit"),
    path("<slug:username>/", views.profile_detail, name="detail"),
]