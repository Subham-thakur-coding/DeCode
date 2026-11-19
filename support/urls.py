
from django.urls import path

from . import views


app_name = "support"


urlpatterns = [
    # Contact Us
    path(
        "contact/",
        views.contact,
        name="contact",
    ),
    path(
        "contact/success/",
        views.contact_success,
        name="contact_success",
    ),

    # Bug Reporting
    path(
        "bugs/report/",
        views.submit_bug_report,
        name="submit_bug_report",
    ),
    path(
        "bugs/my-reports/",
        views.my_bug_reports,
        name="my_bug_reports",
    ),
    path(
        "bugs/my-reports/<str:tracking_id>/",
        views.bug_report_detail,
        name="bug_report_detail",
    ),

    path(
        "bugs/my-reports/<str:tracking_id>/screenshot/",
        views.bug_report_screenshot,
        name="bug_report_screenshot",
    ),
]
