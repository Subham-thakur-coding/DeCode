from django.contrib import admin

from .models import DeveloperProfile, Skill


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(DeveloperProfile)
class DeveloperProfileAdmin(admin.ModelAdmin):
    list_display = (
        "username",
        "user",
        "experience_level",
        "available_for_collaboration",
        "created_at",
    )

    list_filter = (
        "experience_level",
        "available_for_collaboration",
        "created_at",
    )

    search_fields = (
        "username",
        "user__email",
        "headline",
        "location",
    )

    filter_horizontal = ("skills",)

    readonly_fields = (
        "created_at",
        "updated_at",
    )