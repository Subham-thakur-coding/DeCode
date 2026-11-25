"""Django admin upload security architecture contracts."""

from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.admin.widgets import (
    FilteredSelectMultiple,
    RelatedFieldWidgetWrapper,
)
from django.test import RequestFactory, TestCase

from profiles.admin import DeveloperProfileAdmin
from profiles.admin_forms import DeveloperProfileAdminForm
from profiles.forms import DeveloperProfileForm
from profiles.models import DeveloperProfile
from support.models import BugReport
from workspace.models import WorkspaceResource


User = get_user_model()


class AdminUploadSecurityContractTests(TestCase):

    def setUp(self):
        self.request = RequestFactory().get("/admin/")

        self.request.user = User(
            email="admin-contract@example.com",
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )

        self.model_admin = admin.site._registry[
            DeveloperProfile
        ]

    def test_profile_admin_registered(self):
        self.assertIsInstance(
            self.model_admin,
            DeveloperProfileAdmin,
        )

    def test_admin_uses_secured_form(self):
        self.assertIs(
            self.model_admin.form,
            DeveloperProfileAdminForm,
        )

    def test_admin_form_inherits_profile_security(self):
        self.assertTrue(
            issubclass(
                DeveloperProfileAdminForm,
                DeveloperProfileForm,
            )
        )

    def test_admin_uses_existing_image_validation(self):
        self.assertIs(
            DeveloperProfileAdminForm.clean_avatar,
            DeveloperProfileForm.clean_avatar,
        )

    def test_admin_uses_existing_malware_inspection(self):
        self.assertIs(
            DeveloperProfileAdminForm.full_clean,
            DeveloperProfileForm.full_clean,
        )

    def test_admin_uses_verified_snapshot_save(self):
        self.assertIs(
            DeveloperProfileAdminForm.save,
            DeveloperProfileForm.save,
        )

    def test_admin_retains_user_assignment(self):
        form_class = self.model_admin.get_form(
            self.request
        )

        self.assertIn(
            "user",
            form_class.base_fields,
        )

    def test_admin_retains_avatar_upload(self):
        form_class = self.model_admin.get_form(
            self.request
        )

        self.assertIsInstance(
            form_class.base_fields["avatar"],
            forms.ImageField,
        )

    def test_admin_retains_skills_widget(self):
        form_class = self.model_admin.get_form(
            self.request
        )

        widget = form_class.base_fields["skills"].widget

        while isinstance(widget, RelatedFieldWidgetWrapper):
            widget = widget.widget

        self.assertIsInstance(
            widget,
            FilteredSelectMultiple,
        )

    def test_admin_preserves_original_field_set(self):
        class OriginalAdmin(admin.ModelAdmin):
            readonly_fields = (
                "created_at",
                "updated_at",
            )
            filter_horizontal = ("skills",)

        original = OriginalAdmin(
            DeveloperProfile,
            admin.site,
        )

        original_fields = original.get_form(
            self.request
        ).base_fields

        secured_fields = self.model_admin.get_form(
            self.request
        ).base_fields

        self.assertEqual(
            set(original_fields),
            set(secured_fields),
        )

    def test_admin_timestamps_remain_readonly(self):
        form_class = self.model_admin.get_form(
            self.request
        )

        for field in ("created_at", "updated_at"):
            self.assertIn(
                field,
                self.model_admin.readonly_fields,
            )

            self.assertNotIn(
                field,
                form_class.base_fields,
            )

    def test_superadmin_add_permission_preserved(self):
        self.assertTrue(
            self.model_admin.has_add_permission(
                self.request
            )
        )

    def test_superadmin_change_permission_preserved(self):
        self.assertTrue(
            self.model_admin.has_change_permission(
                self.request
            )
        )

    def test_superadmin_delete_permission_preserved(self):
        self.assertTrue(
            self.model_admin.has_delete_permission(
                self.request
            )
        )

    def test_ordinary_user_has_no_admin_model_permissions(self):
        self.request.user = User.objects.create_user(
            email="ordinary-contract@example.com",
            password="ControlledTestPassword123!",
            is_staff=False,
            is_superuser=False,
            is_active=True,
        )

        self.assertIsNotNone(self.request.user.pk)

        self.assertFalse(
            admin.site.has_permission(self.request)
        )

        self.assertFalse(
            self.model_admin.has_add_permission(
                self.request
            )
        )

        self.assertFalse(
            self.model_admin.has_change_permission(
                self.request
            )
        )

    def test_bug_report_admin_disallows_creation(self):
        bug_admin = admin.site._registry[BugReport]

        self.assertFalse(
            bug_admin.has_add_permission(
                self.request
            )
        )

    def test_bug_report_screenshot_not_editable_in_admin(self):
        bug_admin = admin.site._registry[BugReport]

        form_class = bug_admin.get_form(
            self.request
        )

        self.assertNotIn(
            "screenshot",
            form_class.base_fields,
        )

        self.assertIn(
            "screenshot_download",
            bug_admin.readonly_fields,
        )

    def test_workspace_file_not_registered_in_admin(self):
        self.assertFalse(
            admin.site.is_registered(
                WorkspaceResource
            )
        )
