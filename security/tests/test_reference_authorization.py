from django.db.models import FileField
from django.db.models.fields.files import FieldFile
from django.test import SimpleTestCase

from security.reference_authorization import (
    authorize_stored_reference,
    require_stored_reference,
)
from security.storage_approval import StorageApprovalError


class StoredReferenceAuthorizationTests(SimpleTestCase):

    def setUp(self):
        self.instance = object()
        self.field = FileField()
        self.field.name = "file"

        self.file_name = "projects/42/resources/clean.txt"

        self.field_file = FieldFile(
            instance=self.instance,
            field=self.field,
            name=self.file_name,
        )

        self.metadata = {
            "storage_backend": "LOCAL",
            "storage_identity": "controlled-storage",
            "size_bytes": 128,
        }

    def scope(self, **overrides):
        arguments = {
            "instance": self.instance,
            "field_name": "file",
            "file_name": self.file_name,
            "storage": self.field_file.storage,
            **self.metadata,
        }
        arguments.update(overrides)

        return authorize_stored_reference(**arguments)

    def verify(self, field_file=None, **overrides):
        metadata = dict(self.metadata)
        metadata.update(overrides)

        return require_stored_reference(
            self.field_file if field_file is None else field_file,
            **metadata,
        )

    def test_authorized_reference(self):
        with self.scope():
            reference = self.verify()

            self.assertIs(
                reference.instance,
                self.instance,
            )
            self.assertEqual(
                reference.file_name,
                self.file_name,
            )

    def test_no_scope_rejected(self):
        with self.assertRaises(StorageApprovalError):
            self.verify()

    def test_scope_expires(self):
        with self.scope():
            self.verify()

        with self.assertRaises(StorageApprovalError):
            self.verify()

    def test_exception_clears_scope(self):
        with self.assertRaises(RuntimeError):
            with self.scope():
                self.verify()
                raise RuntimeError("Controlled failure")

        with self.assertRaises(StorageApprovalError):
            self.verify()

    def test_different_instance_rejected(self):
        other = FieldFile(
            instance=object(),
            field=self.field,
            name=self.file_name,
        )

        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify(other)

    def test_different_field_rejected(self):
        with self.scope(field_name="avatar"):
            with self.assertRaises(StorageApprovalError):
                self.verify()

    def test_different_filename_rejected(self):
        with self.scope(file_name="different.txt"):
            with self.assertRaises(StorageApprovalError):
                self.verify()

    def test_different_storage_rejected(self):
        with self.scope(storage=object()):
            with self.assertRaises(StorageApprovalError):
                self.verify()

    def test_different_backend_rejected(self):
        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify(storage_backend="APPWRITE")

    def test_different_identity_rejected(self):
        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify(storage_identity="other-storage")

    def test_different_size_rejected(self):
        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify(size_bytes=129)

    def test_boolean_size_rejected(self):
        with self.assertRaises(StorageApprovalError):
            with self.scope(size_bytes=True):
                pass

    def test_empty_filename_rejected(self):
        with self.assertRaises(StorageApprovalError):
            with self.scope(file_name=""):
                pass

    def test_uncommitted_reference_rejected(self):
        self.field_file._committed = False

        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify()

    def test_nested_scope_restores_outer_scope(self):
        with self.scope():
            self.verify()

            with self.scope(file_name="different.txt"):
                with self.assertRaises(StorageApprovalError):
                    self.verify()

            self.verify()

        with self.assertRaises(StorageApprovalError):
            self.verify()

    def test_invalid_field_file_rejected(self):
        with self.scope():
            with self.assertRaises(StorageApprovalError):
                self.verify("raw-filename.txt")
