
"""
DeCode durable workspace upload ownership service.

Responsibilities:
- Register durable ACTIVE upload ownership.
- Release an eligible REGISTERED upload using its owner token.
- Keep upload ownership separate from recovery leases.

SECURITY BOUNDARY:

This service does not upload, read, or delete physical files.

Releasing ownership does not prove that a storage operation
has stopped, nor does it authorize physical orphan cleanup.

Storage-specific recovery and deletion safeguards must be
implemented and verified separately.
"""

import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from workspace.storage_upload_models import StorageUploadIntent

from .storage_identity import validate_workspace_storage_name


def register_active_upload(
    *,
    storage_backend,
    storage_identity,
    file_name,
):
    """
    Register a durable upload intent with a unique owner.

    Returns:
        (intent, upload_owner_token)

    Registration must occur outside an existing transaction
    so the intent is committed before physical upload begins.
    """

    connection = transaction.get_connection(using="default")

    if connection.in_atomic_block:
        raise ValidationError(
            "Active upload registration requires an "
            "independent database transaction."
        )

    validate_workspace_storage_name(file_name)

    if not isinstance(storage_identity, str):
        raise ValidationError(
            "A valid storage identity is required."
        )

    if not storage_identity or len(storage_identity) > 500:
        raise ValidationError(
            "A valid storage identity is required."
        )

    valid_backends = {
        StorageUploadIntent.StorageBackend.LOCAL,
        StorageUploadIntent.StorageBackend.APPWRITE,
    }

    if storage_backend not in valid_backends:
        raise ValidationError(
            "Unsupported workspace storage backend."
        )

    if len(file_name) > 500:
        raise ValidationError(
            "Workspace storage filename is too long."
        )

    owner_token = uuid.uuid4()

    intent = StorageUploadIntent.objects.create(
        storage_backend=storage_backend,
        storage_identity=storage_identity,
        file_name=file_name,
        status=StorageUploadIntent.Status.REGISTERED,
        upload_owner_state=(
            StorageUploadIntent.UploadOwnerState.ACTIVE
        ),
        upload_owner_token=owner_token,
    )

    return intent, owner_token


def release_upload_ownership(
    *,
    intent_id,
    owner_token,
):
    """
    Release original ownership of an uncommitted upload.

    Returns True only when the database transition succeeds.

    Requirements:
    - Valid UUID owner token.
    - REGISTERED upload intent.
    - ACTIVE original ownership.
    - Matching original ownership token.
    - No linked resource.
    - No recovery lease token or expiry.

    The conditional UPDATE is atomic and protects against
    duplicate release and concurrent ownership changes.

    This function does not modify recovery status, remove
    the original owner token, or touch physical storage.

    IMPORTANT:
    Call only after the original upload operation has
    definitively stopped. A released state alone is not
    proof that physical cleanup is safe.
    """

    if not isinstance(owner_token, uuid.UUID):
        return False

    now = timezone.now()

    updated = (
        StorageUploadIntent.objects
        .filter(
            pk=intent_id,
            status=StorageUploadIntent.Status.REGISTERED,
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            ),
            upload_owner_token=owner_token,
            resource_id__isnull=True,
            lease_token__isnull=True,
            lease_expires_at__isnull=True,
        )
        .update(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.RELEASED
            ),
            updated_at=now,
        )
    )

    return updated == 1
