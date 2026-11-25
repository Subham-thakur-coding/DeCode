from unittest.mock import patch

from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import F, QuerySet
from django.test import SimpleTestCase

from security.querysets import (
    PROTECTED_ORM_FIELDS,
    ProtectedUploadManager,
    ProtectedUploadQuerySet,
    UPLOAD_FIELDS,
)
from security.storage_approval import StorageApprovalError


class ProtectedUploadQuerySetTests(SimpleTestCase):

    def queryset(self, label):
        return ProtectedUploadQuerySet(
            model=apps.get_model(label),
            using="default",
        )

    def test_all_protected_fields_reject_update(self):
        for label, fields in PROTECTED_ORM_FIELDS.items():
            for field in fields:
                with self.subTest(model=label, field=field):
                    qs = self.queryset(label)

                    with patch.object(QuerySet, "update") as parent:
                        with self.assertRaises(StorageApprovalError):
                            qs.update(**{field: "unauthorized"})

                        parent.assert_not_called()

    def test_expression_updates_rejected(self):
        for label, field in UPLOAD_FIELDS.items():
            with self.subTest(model=label):
                qs = self.queryset(label)

                with patch.object(QuerySet, "update") as parent:
                    with self.assertRaises(StorageApprovalError):
                        qs.update(**{field: F(field)})

                    parent.assert_not_called()

    def test_protected_bulk_updates_rejected(self):
        for label, fields in PROTECTED_ORM_FIELDS.items():
            for field in fields:
                with self.subTest(model=label, field=field):
                    qs = self.queryset(label)

                    with patch.object(QuerySet, "bulk_update") as parent:
                        with self.assertRaises(StorageApprovalError):
                            qs.bulk_update([], [field])

                        parent.assert_not_called()

    def test_bulk_create_rejects_stored_references(self):
        for label, field in UPLOAD_FIELDS.items():
            with self.subTest(model=label):
                qs = self.queryset(label)
                obj = qs.model()

                setattr(obj, field, "unauthorized/file.txt")

                with patch.object(QuerySet, "bulk_create") as parent:
                    with self.assertRaises(StorageApprovalError):
                        qs.bulk_create([obj])

                    parent.assert_not_called()

    def test_bulk_create_rejects_raw_uploads(self):
        for label, field in UPLOAD_FIELDS.items():
            with self.subTest(model=label):
                qs = self.queryset(label)
                obj = qs.model()

                upload = SimpleUploadedFile(
                    "unapproved.txt",
                    b"Controlled test content.",
                )
                self.addCleanup(upload.close)

                setattr(obj, field, upload)

                with patch.object(QuerySet, "bulk_create") as parent:
                    with self.assertRaises(StorageApprovalError):
                        qs.bulk_create([obj])

                    parent.assert_not_called()

    def test_bulk_conflict_updates_rejected(self):
        for label, field in UPLOAD_FIELDS.items():
            with self.subTest(model=label):
                qs = self.queryset(label)

                with patch.object(QuerySet, "bulk_create") as parent:
                    with self.assertRaises(StorageApprovalError):
                        qs.bulk_create(
                            [],
                            update_conflicts=True,
                            update_fields=[field],
                            unique_fields=["id"],
                        )

                    parent.assert_not_called()

    def test_non_file_update_preserved(self):
        qs = self.queryset("profiles.developerprofile")

        with patch.object(
            QuerySet,
            "update",
            return_value=2,
        ) as parent:
            result = qs.update(headline="Updated headline")

        self.assertEqual(result, 2)
        parent.assert_called_once_with(
            headline="Updated headline",
        )

    def test_non_file_bulk_update_preserved(self):
        qs = self.queryset("support.bugreport")

        with patch.object(
            QuerySet,
            "bulk_update",
            return_value=1,
        ) as parent:
            result = qs.bulk_update(
                [],
                ["status"],
                batch_size=10,
            )

        self.assertEqual(result, 1)
        parent.assert_called_once_with(
            [],
            ("status",),
            batch_size=10,
        )

    def test_empty_avatar_bulk_creation_preserved(self):
        qs = self.queryset("profiles.developerprofile")
        obj = qs.model(avatar="")

        with patch.object(
            QuerySet,
            "bulk_create",
            return_value=[obj],
        ) as parent:
            result = qs.bulk_create([obj])

        self.assertEqual(result, [obj])
        parent.assert_called_once()

    def test_empty_screenshot_bulk_creation_preserved(self):
        qs = self.queryset("support.bugreport")
        obj = qs.model(screenshot=None)

        with patch.object(
            QuerySet,
            "bulk_create",
            return_value=[obj],
        ) as parent:
            result = qs.bulk_create([obj])

        self.assertEqual(result, [obj])
        parent.assert_called_once()

    def test_workspace_file_bulk_creation_rejected(self):
        qs = self.queryset("workspace.workspaceresource")
        obj = qs.model(resource_type="FILE")

        with patch.object(QuerySet, "bulk_create") as parent:
            with self.assertRaises(StorageApprovalError):
                qs.bulk_create([obj])

            parent.assert_not_called()

    def test_workspace_link_bulk_creation_preserved(self):
        qs = self.queryset("workspace.workspaceresource")
        obj = qs.model(
            resource_type="LINK",
            external_url="https://example.com/",
        )

        with patch.object(
            QuerySet,
            "bulk_create",
            return_value=[obj],
        ) as parent:
            result = qs.bulk_create([obj])

        self.assertEqual(result, [obj])
        parent.assert_called_once()

    def test_workspace_link_with_storage_identity_rejected(self):
        qs = self.queryset("workspace.workspaceresource")
        obj = qs.model(
            resource_type="LINK",
            external_url="https://example.com/",
            storage_identity="unauthorized",
        )

        with patch.object(QuerySet, "bulk_create") as parent:
            with self.assertRaises(StorageApprovalError):
                qs.bulk_create([obj])

            parent.assert_not_called()

    def test_workspace_link_without_url_rejected(self):
        qs = self.queryset("workspace.workspaceresource")
        obj = qs.model(resource_type="LINK")

        with patch.object(QuerySet, "bulk_create") as parent:
            with self.assertRaises(StorageApprovalError):
                qs.bulk_create([obj])

            parent.assert_not_called()

    def test_mixed_bulk_creation_rejected_before_parent(self):
        qs = self.queryset("profiles.developerprofile")

        valid = qs.model(avatar="")
        invalid = qs.model(avatar="unauthorized/avatar.png")

        with patch.object(QuerySet, "bulk_create") as parent:
            with self.assertRaises(StorageApprovalError):
                qs.bulk_create(iter([valid, invalid]))

            parent.assert_not_called()

    def test_queryset_cloning_preserves_protection(self):
        qs = self.queryset("profiles.developerprofile")

        cloned = qs.filter(pk=1).using("default").all()

        self.assertIsInstance(
            cloned,
            ProtectedUploadQuerySet,
        )

        with self.assertRaises(StorageApprovalError):
            cloned.update(avatar="unauthorized.png")

    def test_manager_uses_protected_queryset(self):
        manager = ProtectedUploadManager()
        manager.model = apps.get_model("profiles.DeveloperProfile")

        self.assertIsInstance(
            manager.get_queryset(),
            ProtectedUploadQuerySet,
        )

    async def test_async_update_rejected(self):
        qs = self.queryset("profiles.developerprofile")

        with self.assertRaises(StorageApprovalError):
            await qs.aupdate(avatar="unauthorized.png")

    async def test_async_bulk_update_rejected(self):
        qs = self.queryset("support.bugreport")

        with self.assertRaises(StorageApprovalError):
            await qs.abulk_update([], ["screenshot"])

    async def test_async_bulk_create_rejected(self):
        qs = self.queryset("profiles.developerprofile")
        obj = qs.model(avatar="unauthorized.png")

        with self.assertRaises(StorageApprovalError):
            await qs.abulk_create([obj])
