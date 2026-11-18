
from django.contrib import admin

from .models import (
    Conversation,
    ConversationMember,
    Message,
)


class ConversationMemberInline(admin.TabularInline):
    model = ConversationMember
    extra = 0
    readonly_fields = (
        "user",
        "role",
        "joined_at",
    )

    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "conversation_type",
        "title",
        "created_by",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "conversation_type",
        "created_at",
    )

    search_fields = (
        "title",
        "created_by__email",
    )

    readonly_fields = (
        "conversation_type",
        "title",
        "created_by",
        "user_low",
        "user_high",
        "created_at",
        "updated_at",
    )

    inlines = [
        ConversationMemberInline,
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ConversationMember)
class ConversationMemberAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "conversation",
        "user",
        "role",
        "joined_at",
    )

    list_filter = (
        "role",
        "joined_at",
    )

    search_fields = (
        "user__email",
        "conversation__title",
    )

    readonly_fields = (
        "conversation",
        "user",
        "role",
        "joined_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "conversation",
        "sender",
        "created_at",
    )

    list_filter = (
        "created_at",
    )

    search_fields = (
        "sender__email",
        "body",
    )

    readonly_fields = (
        "conversation",
        "sender",
        "body",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
