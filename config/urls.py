from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from netvibe_control_integration.views import trigger_health_report


urlpatterns = [
    path("admin/", admin.site.urls),

    path(
        "internal/netvibe-control/report-health/",
        trigger_health_report,
        name="netvibe_control_manual_health_report",
    ),

    path("", include("core.urls")),

    path("accounts/", include("accounts.urls")),
    path("auth/", include("allauth.urls")),

    path("developers/", include("profiles.urls")),
    path("connections/", include("connections.urls")),

    path("projects/", include("projects.urls")),
    path("workspace/", include("workspace.urls")),

    path("messages/", include("chat.urls")),
    path("community/", include("community.urls")),

    path("github/", include("github_integration.urls")),
    path("notifications/", include("notifications.urls")),

    path("moderation/", include("moderation.urls")),

    # Module 12 - Contact Support & Bug Reporting
    path("", include("support.urls")),

    # NetVibe Ecosystem Newsletter
    path("newsletter/", include("newsletter.urls")),
]


if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
