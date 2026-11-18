
from django.contrib import admin

from .models import (
    Project,
    ProjectApplication,
    ProjectMembership,
    ProjectRole,
)


class ProjectRoleInline(admin.TabularInline):
    model = ProjectRole
    extra = 0
    show_change_link = True


class ProjectMembershipInline(admin.TabularInline):
    model = ProjectMembership
    extra = 0
    readonly_fields = ("joined_at",)


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "status",
        "is_public",
        "created_at",
    )
    list_filter = ("status", "is_public", "created_at")
    search_fields = ("title", "summary", "owner__email")
    readonly_fields = ("created_at", "updated_at")
    prepopulated_fields = {"slug": ("title",)}
    filter_horizontal = ("required_skills",)
    inlines = (ProjectRoleInline, ProjectMembershipInline)


@admin.register(ProjectRole)
class ProjectRoleAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "positions", "is_open")
    list_filter = ("is_open",)
    search_fields = ("title", "project__title")
    filter_horizontal = ("required_skills",)


@admin.register(ProjectApplication)
class ProjectApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "applicant",
        "project",
        "role",
        "status",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = ("applicant__email", "project__title")
    readonly_fields = ("created_at", "updated_at")


@admin.register(ProjectMembership)
class ProjectMembershipAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "project",
        "membership_role",
        "joined_at",
    )
    list_filter = ("membership_role",)
    search_fields = ("user__email", "project__title")
    readonly_fields = ("joined_at",)
