
from .models import Notification


def notification_context(request):
    """
    Make the authenticated user's unread notification
    count available to Django templates.

    Anonymous and inactive users receive zero.
    """

    user = getattr(request, "user", None)

    if (
        user is None
        or not user.is_authenticated
        or not user.is_active
    ):
        return {
            "navbar_unread_notifications": 0,
        }

    unread_count = Notification.objects.filter(
        recipient=user,
        is_read=False,
    ).count()

    return {
        "navbar_unread_notifications": unread_count,
    }
