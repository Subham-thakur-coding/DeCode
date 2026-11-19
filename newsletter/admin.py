
from django.contrib import admin

from .models import NewsletterSubscriber


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    """
    Admin interface for managing NetVibe newsletter subscribers.

    Subscription status is read-only because verification and
    unsubscribe transitions must use the controlled service flow.
    """

    list_display = (
        "email",
        "status",
        "verification_state",
        "created_at",
        "verified_at",
        "unsubscribed_at",
    )

    list_filter = (
        "status",
        "created_at",
        "verified_at",
        "unsubscribed_at",
    )

    search_fields = (
        "email",
    )

    ordering = (
        "-created_at",
    )

    readonly_fields = (
        "id",
        "status",
        "verification_token",
        "unsubscribe_token",
        "created_at",
        "updated_at",
        "verified_at",
        "unsubscribed_at",
    )

    list_per_page = 50

    date_hierarchy = "created_at"

    actions = None

    def has_add_permission(self, request):
        """
        Subscriptions must originate from the verified
        newsletter subscription workflow.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Prevent manual modification of subscriber records.
        """
        return False

    def has_delete_permission(self, request, obj=None):
        """
        Prevent accidental deletion of subscription history.
        """
        return False

    @admin.display(
        description="Email verified",
        boolean=True,
    )
    def verification_state(self, obj):
        return obj.is_verified
