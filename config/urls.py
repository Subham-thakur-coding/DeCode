
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path


urlpatterns = [
    path("admin/", admin.site.urls),

    path("", include("core.urls")),

    path("accounts/", include("accounts.urls")),

    path("auth/", include("allauth.urls")),

    path("developers/", include("profiles.urls")),

    path("connections/", include("connections.urls")),

    path("projects/", include("projects.urls")),

    # Module 7 - Project Workspace
    path("workspace/", include("workspace.urls")),

    # Module 8 - Messaging
    path("messages/", include("chat.urls")),

    path("community/", include("community.urls")),

    # Module 9 - GitHub Integration
    path(
        "github/",
        include("github_integration.urls"),
    ),

    # Module 10 - Notifications
    path(
        "notifications/",
        include("notifications.urls"),
    ),
]


if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )