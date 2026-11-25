from django.apps import apps
from django.db.models import F
from django.test import TestCase

from security.querysets import (
    ProtectedUploadManager,
    ProtectedUploadQuerySet,
    UPLOAD_FIELDS,
)
from security.storage_approval import StorageApprovalError


class ProtectedORMIntegrationTests(TestCase):

    def managers(self, model):
        return (
            model.objects,
            model._default_manager,
            model._base_manager,
        )

    def test_all_manager_paths_protected(self):
        for label in UPLOAD_FIELDS:
            model = apps.get_model(label)

            for manager in self.managers(model):
                with self.subTest(model=label):
                    self.assertIsInstance(
                        manager,
                        ProtectedUploadManager,
                    )

                    self.assertIsInstance(
                        manager.all(),
                        ProtectedUploadQuerySet,
                    )

    def test_direct_reference_updates_blocked(self):
        for label, field in UPLOAD_FIELDS.items():
            model = apps.get_model(label)

            for manager in self.managers(model):
                with self.subTest(model=label):
                    with self.assertRaises(StorageApprovalError):
                        manager.filter(pk=-1).update(
                            **{field: "unauthorized/file.txt"}
                        )

    def test_expression_updates_blocked(self):
        for label, field in UPLOAD_FIELDS.items():
            model = apps.get_model(label)

            with self.subTest(model=label):
                with self.assertRaises(StorageApprovalError):
                    model.objects.update(
                        **{field: F(field)}
                    )

    def test_bulk_reference_creation_blocked(self):
        for label, field in UPLOAD_FIELDS.items():
            model = apps.get_model(label)

            for manager in self.managers(model):
                with self.subTest(model=label):
                    obj = model(
                        **{field: "unauthorized/file.txt"}
                    )

                    before = manager.count()

                    with self.assertRaises(StorageApprovalError):
                        manager.bulk_create([obj])

                    self.assertEqual(
                        manager.count(),
                        before,
                    )

    def test_bulk_reference_updates_blocked(self):
        for label, field in UPLOAD_FIELDS.items():
            model = apps.get_model(label)

            for manager in self.managers(model):
                with self.subTest(model=label):
                    obj = model(
                        pk=-1,
                        **{field: "unauthorized/file.txt"},
                    )

                    with self.assertRaises(StorageApprovalError):
                        manager.bulk_update([obj], [field])

    def test_workspace_metadata_updates_blocked(self):
        model = apps.get_model("workspace.WorkspaceResource")

        fields = (
            "file_size",
            "storage_backend",
            "storage_identity",
            "original_filename",
            "resource_type",
            "external_url",
        )

        for field in fields:
            with self.subTest(field=field):
                with self.assertRaises(StorageApprovalError):
                    model.objects.filter(pk=-1).update(
                        **{field: "unauthorized"}
                    )

    def test_ordinary_bug_report_creation_preserved(self):
        model = apps.get_model("support.BugReport")

        report = model.objects.create(
            title="Controlled security regression",
            description="Ordinary model creation.",
        )

        self.assertIsNotNone(report.pk)
        self.assertFalse(report.screenshot)

    def test_non_file_update_preserved(self):
        model = apps.get_model("support.BugReport")

        report = model.objects.create(
            title="Controlled regression",
            description="Non-file update test.",
        )

        updated = model.objects.filter(pk=report.pk).update(
            status="RESOLVED",
        )

        self.assertEqual(updated, 1)

        report.refresh_from_db()

        self.assertEqual(report.status, "RESOLVED")

    def test_non_file_bulk_update_preserved(self):
        model = apps.get_model("support.BugReport")

        report = model.objects.create(
            title="Controlled regression",
            description="Non-file bulk update test.",
        )

        report.status = "CLOSED"

        updated = model.objects.bulk_update(
            [report],
            ["status"],
        )

        self.assertEqual(updated, 1)

        report.refresh_from_db()

        self.assertEqual(report.status, "CLOSED")

    def test_non_file_bulk_creation_preserved(self):
        model = apps.get_model("support.BugReport")

        before = model.objects.count()

        model.objects.bulk_create([
            model(
                title="Controlled bulk creation",
                description="No uploaded file.",
            ),
        ])

        self.assertEqual(
            model.objects.count(),
            before + 1,
        )
