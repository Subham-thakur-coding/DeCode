from django.db.models.signals import pre_save

from security.persistence import require_model_file_approval
from security.reference_authorization import require_stored_reference
from security.storage_approval import StorageApprovalError


PROTECTED_FIELDS = {
    "profiles.developerprofile": "avatar",
    "support.bugreport": "screenshot",
    "workspace.workspaceresource": "file",
}


def protect_model_upload(
    sender,
    instance,
    raw=False,
    using=None,
    update_fields=None,
    **kwargs,
):
    field_name = PROTECTED_FIELDS.get(
        sender._meta.label_lower
    )

    if field_name is None:
        return

    field = sender._meta.get_field(field_name)

    if update_fields is not None:
        if not {
            field.name,
            field.attname,
        }.intersection(update_fields):
            return

    field_file = getattr(instance, field_name)

    previous_name = None

    if instance.pk is not None:
        previous_name = (
            sender._base_manager.using(using)
            .filter(pk=instance.pk)
            .values_list(field_name, flat=True)
            .first()
        )

    try:
        require_model_file_approval(
            field_file,
            previous_name=previous_name,
        )
    except StorageApprovalError:
        if (
            sender._meta.label_lower
            != "workspace.workspaceresource"
            or not field_file._committed
            or not field_file.name
            or raw
        ):
            raise

        require_stored_reference(
            field_file,
            storage_backend=instance.storage_backend,
            storage_identity=instance.storage_identity,
            size_bytes=instance.file_size,
        )


def register_model_guards():
    pre_save.connect(
        protect_model_upload,
        dispatch_uid="decode.security.protect_model_upload",
        weak=False,
    )
