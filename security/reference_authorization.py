from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from django.db.models.fields.files import FieldFile

from security.storage_approval import StorageApprovalError


@dataclass(frozen=True, slots=True)
class StoredReference:
    instance: object
    field_name: str
    file_name: str
    storage: object
    storage_backend: str
    storage_identity: str
    size_bytes: int


_active_reference = ContextVar(
    "active_stored_reference",
    default=None,
)


@contextmanager
def authorize_stored_reference(
    instance,
    *,
    field_name,
    file_name,
    storage,
    storage_backend,
    storage_identity,
    size_bytes,
):
    """Scope a trusted service's reference to one model instance.

    The caller must already have completed an approved storage
    write and verified the relevant upload journal ownership.
    This scope does not independently prove a physical write.
    """

    if (
        not isinstance(field_name, str)
        or not field_name
        or not isinstance(file_name, str)
        or not file_name
        or storage is None
        or not isinstance(storage_backend, str)
        or not storage_backend
        or not isinstance(storage_identity, str)
        or not storage_identity
        or type(size_bytes) is not int
        or size_bytes <= 0
    ):
        raise StorageApprovalError(
            "Invalid stored reference authorization."
        )

    reference = StoredReference(
        instance=instance,
        field_name=field_name,
        file_name=file_name,
        storage=storage,
        storage_backend=storage_backend,
        storage_identity=storage_identity,
        size_bytes=size_bytes,
    )

    token = _active_reference.set(reference)

    try:
        yield
    finally:
        _active_reference.reset(token)


def require_stored_reference(
    field_file,
    *,
    storage_backend,
    storage_identity,
    size_bytes,
):
    """Validate the current trusted persistence scope."""

    reference = _active_reference.get()

    if (
        reference is None
        or not isinstance(field_file, FieldFile)
        or not field_file._committed
        or reference.instance is not field_file.instance
        or reference.field_name != field_file.field.name
        or reference.file_name != field_file.name
        or reference.storage is not field_file.storage
        or reference.storage_backend != storage_backend
        or reference.storage_identity != storage_identity
        or type(size_bytes) is not int
        or reference.size_bytes != size_bytes
    ):
        raise StorageApprovalError(
            "Stored file reference is not authorized."
        )

    return reference
