
from django.urls import path

from . import views
from . import support_views


app_name = "moderation"


urlpatterns = [
    path(
        "report/<str:target_type>/<int:target_id>/",
        views.submit_report_view,
        name="submit_report",
    ),
    path(
        "reports/<int:report_id>/submitted/",
        views.report_success,
        name="report_success",
    ),
    path(
        "dashboard/",
        views.moderator_dashboard,
        name="moderator_dashboard",
    ),
    path(
        "dashboard/reports/<int:report_id>/hide-post/",
        views.moderator_hide_post,
        name="moderator_hide_post",
    ),
    path(
        "dashboard/reports/<int:report_id>/hide-comment/",
        views.moderator_hide_comment,
        name="moderator_hide_comment",
    ),
    path(
        "dashboard/reports/<int:report_id>/restrict-account/",
        views.moderator_restrict_account,
        name="moderator_restrict_account",
    ),
    path(
        "dashboard/reports/<int:report_id>/<str:action>/",
        views.moderator_report_action,
        name="moderator_report_action",
    ),
    path(
        "dashboard/reports/<int:report_id>/",
        views.moderator_report_detail,
        name="moderator_report_detail",
    ),
]


# Superadmin-only support management.
urlpatterns += [
    path(
        "dashboard/support/<str:kind>/",
        support_views.support_queue,
        name="support_queue",
    ),
    path(
        "dashboard/support/<str:kind>/<int:record_id>/",
        support_views.support_detail,
        name="support_detail",
    ),
]
