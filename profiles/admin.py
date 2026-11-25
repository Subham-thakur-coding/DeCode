from django.contrib import admin

from security.incident_handlers import handle_upload_rejection
from security.incidents import UploadIncidentSource

from .admin_forms import DeveloperProfileAdminForm
from .models import DeveloperProfile, Skill


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(DeveloperProfile)
class DeveloperProfileAdmin(admin.ModelAdmin):
    form = DeveloperProfileAdminForm

    def get_form(self, request, obj=None, **kwargs):
        base_form = super().get_form(
            request,
            obj,
            **kwargs,
        )

        class RequestBoundProfileForm(base_form):

            def full_clean(self):
                super().full_clean()

                handle_upload_rejection(
                    request=request,
                    source=UploadIncidentSource.ADMIN_AVATAR,
                    result=self.avatar_security_result,
                )

        return RequestBoundProfileForm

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