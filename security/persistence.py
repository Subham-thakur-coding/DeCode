from django.db.models.fields.files import FieldFile

from security.storage_approval import (
    StorageApprovalError,
    require_storage_approval,
)


def require_model_file_approval(
    field_file,
    *,
    previous_name=None,
):
    """Validate a file before ordinary model persistence."""

    if not isinstance(field_file, FieldFile):
        raise StorageApprovalError(
            "Invalid model file reference."
        )

    if not field_file.name:
        if (
            not field_file._committed
            and field_file._file is not None
        ):
            raise StorageApprovalError(
                "Unnamed uploads are not permitted."
            )
        return

    if not field_file._committed:
        require_storage_approval(field_file.file)
        return

    if (
        isinstance(previous_name, str)
        and previous_name
        and field_file.name == previous_name
    ):
        return

    raise StorageApprovalError(
        "New stored file references require authorization."
    )
