
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .models import Notification
from .services import (
    get_unread_count,
    get_user_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)


PAGE_SIZE = 20


def _active_user_required(request):
    if not request.user.is_active:
        return HttpResponseForbidden(
            "Your account is inactive."
        )
    return None


@login_required
def notification_center(request):
    denied = _active_user_required(request)
    if denied is not None:
        return denied

    selected_filter = request.GET.get("filter", "all")

    if selected_filter not in ("all", "unread"):
        selected_filter = "all"

    notifications = get_user_notifications(request.user)

    if selected_filter == "unread":
        notifications = notifications.filter(is_read=False)

    paginator = Paginator(notifications, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "notifications/center.html",
        {
            "page_obj": page_obj,
            "notifications": page_obj.object_list,
            "selected_filter": selected_filter,
            "unread_count": get_unread_count(request.user),
        },
    )


@login_required
@require_POST
def notification_mark_read(request, notification_id):
    denied = _active_user_required(request)
    if denied is not None:
        return denied

    # Do not reveal whether another user's notification exists.
    if not Notification.objects.filter(
        pk=notification_id,
        recipient=request.user,
    ).exists():
        raise Http404("Notification not found.")

    mark_notification_read(
        user=request.user,
        notification_id=notification_id,
    )

    return redirect("notifications:center")


@login_required
@require_POST
def notification_mark_all_read(request):
    denied = _active_user_required(request)
    if denied is not None:
        return denied

    mark_all_notifications_read(user=request.user)

    return redirect("notifications:center")
