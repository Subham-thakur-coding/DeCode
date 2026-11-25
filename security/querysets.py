from django.db import models
from django.db.models.fields.files import FieldFile

from security.storage_approval import StorageApprovalError


PROTECTED_ORM_FIELDS = {
    "profiles.developerprofile": frozenset({
        "avatar",
    }),
    "support.bugreport": frozenset({
        "screenshot",
    }),
    "workspace.workspaceresource": frozenset({
        "file",
        "file_size",
        "storage_backend",
        "storage_identity",
        "original_filename",
        "resource_type",
        "external_url",
    }),
}


UPLOAD_FIELDS = {
    "profiles.developerprofile": "avatar",
    "support.bugreport": "screenshot",
    "workspace.workspaceresource": "file",
}


class ProtectedUploadQuerySet(models.QuerySet):
    """Prevent bulk operations from bypassing upload approval."""

    def _reject_protected_fields(self, fields):
        protected = PROTECTED_ORM_FIELDS.get(
            self.model._meta.label_lower,
            frozenset(),
        )

        if protected.intersection(fields):
            raise StorageApprovalError(
                "Protected upload fields require ordinary "
                "authorized model persistence."
            )

    def update(self, **kwargs):
        self._reject_protected_fields(kwargs)

        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        fields = tuple(fields)

        self._reject_protected_fields(fields)

        return super().bulk_update(
            objs,
            fields,
            batch_size=batch_size,
        )

    def bulk_create(
        self,
        objs,
        batch_size=None,
        ignore_conflicts=False,
        update_conflicts=False,
        update_fields=None,
        unique_fields=None,
    ):
        if update_fields is not None:
            update_fields = tuple(update_fields)
            self._reject_protected_fields(update_fields)

        objs = list(objs)

        label = self.model._meta.label_lower
        field_name = UPLOAD_FIELDS.get(label)

        if field_name is not None:
            for obj in objs:
                field_file = getattr(obj, field_name)

                if (
                    not isinstance(field_file, FieldFile)
                    or not field_file._committed
                    or bool(field_file.name)
                ):
                    raise StorageApprovalError(
                        "File uploads and stored references "
                        "are prohibited in bulk creation."
                    )

                if label == "workspace.workspaceresource":
                    if (
                        obj.resource_type != "LINK"
                        or obj.storage_backend
                        or obj.storage_identity
                        or obj.original_filename
                        or obj.file_size is not None
                        or not obj.external_url
                    ):
                        raise StorageApprovalError(
                            "Invalid bulk workspace resource."
                        )

        return super().bulk_create(
            objs,
            batch_size=batch_size,
            ignore_conflicts=ignore_conflicts,
            update_conflicts=update_conflicts,
            update_fields=update_fields,
            unique_fields=unique_fields,
        )


class ProtectedUploadManager(
    models.Manager.from_queryset(ProtectedUploadQuerySet)
):
    """Manager for models containing protected upload fields."""

    use_in_migrations = False
