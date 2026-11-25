from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import FileField
from django.db.models.fields.files import FieldFile
from django.test import SimpleTestCase

from security.persistence import require_model_file_approval
from security.storage_approval import StorageApprovalError
from security.tests.approved_uploads import make_approved_upload


class ModelFileApprovalTests(SimpleTestCase):
    def make_field(self, name=None, upload=None):
        field = FileField()
        field.name = "file"

        field_file = FieldFile(
            instance=None,
            field=field,
            name=name,
        )

        if upload is not None:
            field_file.file = upload
            field_file._committed = False

        return field_file

    def test_empty_optional_file(self):
        require_model_file_approval(
            self.make_field("")
        )

    def test_null_optional_file(self):
        require_model_file_approval(
            self.make_field(None)
        )

    def test_existing_reference(self):
        require_model_file_approval(
            self.make_field("existing.txt"),
            previous_name="existing.txt",
        )

    def test_remove_existing_reference(self):
        require_model_file_approval(
            self.make_field(""),
            previous_name="existing.txt",
        )

    def test_new_reference_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_model_file_approval(
                self.make_field("unverified.txt")
            )

    def test_replacement_reference_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_model_file_approval(
                self.make_field("other.txt"),
                previous_name="existing.txt",
            )

    def test_raw_upload_rejected(self):
        with SimpleUploadedFile(
            "raw.txt", b"unverified"
        ) as upload:
            with self.assertRaises(StorageApprovalError):
                require_model_file_approval(
                    self.make_field(
                        upload.name, upload
                    )
                )

    def test_approved_upload_accepted(self):
        with SimpleUploadedFile(
            "clean.txt", b"verified content"
        ) as upload:
            verified = make_approved_upload(upload)

            with verified.open_upload() as approved:
                require_model_file_approval(
                    self.make_field(
                        approved.name, approved
                    )
                )

    def test_closed_approved_upload_rejected(self):
        with SimpleUploadedFile(
            "clean.txt", b"verified content"
        ) as upload:
            verified = make_approved_upload(upload)
            approved = verified.create_upload()
            approved.close()

            with self.assertRaises(StorageApprovalError):
                require_model_file_approval(
                    self.make_field(
                        approved.name, approved
                    )
                )

    def test_unnamed_upload_rejected(self):
        with SimpleUploadedFile(
            "raw.txt", b"unverified"
        ) as upload:
            with self.assertRaises(StorageApprovalError):
                require_model_file_approval(
                    self.make_field(None, upload)
                )

    def test_invalid_field_rejected(self):
        with self.assertRaises(StorageApprovalError):
            require_model_file_approval("file.txt")

    def test_existing_name_does_not_approve_raw_upload(self):
        with SimpleUploadedFile(
            "existing.txt", b"unverified replacement"
        ) as upload:
            with self.assertRaises(StorageApprovalError):
                require_model_file_approval(
                    self.make_field(
                        upload.name, upload
                    ),
                    previous_name="existing.txt",
                )
