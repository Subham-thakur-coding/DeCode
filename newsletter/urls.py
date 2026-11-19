
from django.urls import path

from . import views


app_name = "newsletter"

urlpatterns = [
    path(
        "subscribe/",
        views.subscribe,
        name="subscribe",
    ),
    path(
        "resend/",
        views.resend_verification,
        name="resend",
    ),
    path(
        "verify/<uuid:token>/",
        views.verify,
        name="verify",
    ),
    path(
        "unsubscribe/<uuid:token>/",
        views.unsubscribe,
        name="unsubscribe",
    ),
]
