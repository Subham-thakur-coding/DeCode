from unittest.mock import patch

from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.signals import pre_save
from django.test import TestCase

from security.model_guards import protect_model_upload
from security.storage_approval import StorageApprovalError


class ModelPersistenceGuardTests(TestCase):

    def make_instance(self, label):
        model = apps.get_model(label)
        return model()

    def assert_raw_upload_blocked(self, label, field_name):
        instance = self.make_instance(label)

        upload = SimpleUploadedFile(
            "unapproved.txt",
            b"Unapproved controlled test content.",
            content_type="text/plain",
        )
        self.addCleanup(upload.close)

        setattr(instance, field_name, upload)

        field = instance._meta.get_field(field_name)

        with patch.object(field.storage, "save") as storage_save:
            with self.assertRaises(StorageApprovalError):
                instance.save_base(using="default")

            storage_save.assert_not_called()

    def assert_reference_blocked(self, label, field_name):
        instance = self.make_instance(label)

        setattr(
            instance,
            field_name,
            "unauthorized/reference.txt",
        )

        field = instance._meta.get_field(field_name)

        with patch.object(field.storage, "save") as storage_save:
            with self.assertRaises(StorageApprovalError):
                instance.save_base(using="default")

            storage_save.assert_not_called()

    def assert_empty_allowed(self, label, field_name):
        instance = self.make_instance(label)
        setattr(instance, field_name, "")

        protect_model_upload(
            sender=type(instance),
            instance=instance,
            using="default",
        )

    def assert_receiver_active(self, label):
        model = apps.get_model(label)

        sync_receivers, async_receivers = (
            pre_save._live_receivers(model)
        )

        self.assertIn(
            protect_model_upload,
            sync_receivers + async_receivers,
        )

    def test_avatar_raw_upload_blocked(self):
        self.assert_raw_upload_blocked(
            "profiles.DeveloperProfile",
            "avatar",
        )

    def test_screenshot_raw_upload_blocked(self):
        self.assert_raw_upload_blocked(
            "support.BugReport",
            "screenshot",
        )

    def test_workspace_raw_upload_blocked(self):
        self.assert_raw_upload_blocked(
            "workspace.WorkspaceResource",
            "file",
        )

    def test_avatar_reference_blocked(self):
        self.assert_reference_blocked(
            "profiles.DeveloperProfile",
            "avatar",
        )

    def test_screenshot_reference_blocked(self):
        self.assert_reference_blocked(
            "support.BugReport",
            "screenshot",
        )

    def test_workspace_reference_blocked(self):
        self.assert_reference_blocked(
            "workspace.WorkspaceResource",
            "file",
        )

    def test_empty_avatar_allowed(self):
        self.assert_empty_allowed(
            "profiles.DeveloperProfile",
            "avatar",
        )

    def test_empty_screenshot_allowed(self):
        self.assert_empty_allowed(
            "support.BugReport",
            "screenshot",
        )

    def test_empty_workspace_reference_allowed_by_guard(self):
        self.assert_empty_allowed(
            "workspace.WorkspaceResource",
            "file",
        )

    def test_avatar_receiver_active(self):
        self.assert_receiver_active(
            "profiles.DeveloperProfile",
        )

    def test_screenshot_receiver_active(self):
        self.assert_receiver_active(
            "support.BugReport",
        )

    def test_workspace_receiver_active(self):
        self.assert_receiver_active(
            "workspace.WorkspaceResource",
        )

    def test_non_file_update_preserved(self):
        instance = self.make_instance(
            "profiles.DeveloperProfile",
        )

        instance.avatar = "unrelated/reference.png"

        protect_model_upload(
            sender=type(instance),
            instance=instance,
            using="default",
            update_fields=frozenset({"username"}),
        )

    def test_explicit_file_update_rejected(self):
        instance = self.make_instance(
            "profiles.DeveloperProfile",
        )

        instance.avatar = "unauthorized/avatar.png"

        with self.assertRaises(StorageApprovalError):
            protect_model_upload(
                sender=type(instance),
                instance=instance,
                using="default",
                update_fields=frozenset({"avatar"}),
            )

    def test_raw_fixture_reference_rejected(self):
        instance = self.make_instance(
            "workspace.WorkspaceResource",
        )

        instance.file = "unauthorized/raw.txt"

        with self.assertRaises(StorageApprovalError):
            instance.save_base(
                raw=True,
                using="default",
            )
