
"""
DeCode workspace upload active-owner contract tests.

These tests define the required registration behavior for
durable upload ownership.

No physical files are uploaded or deleted.

Expected initial result:
ImportError until the ownership registration service exists.
"""

import uuid

from django.test import TransactionTestCase

from workspace.storage_upload_models import StorageUploadIntent
from workspace.services.storage_upload_ownership import (
    register_active_upload,
)


class StorageUploadActiveOwnerTests(TransactionTestCase):

    def make_registration(self):
        return {
            "storage_backend": (
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            "storage_identity": "v1:test-storage-identity",
            "file_name": (
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
        }

    def test_registration_creates_active_intent(self):
        intent, owner_token = register_active_upload(
            **self.make_registration()
        )

        self.assertEqual(
            intent.status,
            StorageUploadIntent.Status.REGISTERED,
        )

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertEqual(
            intent.upload_owner_token,
            owner_token,
        )

    def test_registration_generates_uuid_owner_token(self):
        intent, owner_token = register_active_upload(
            **self.make_registration()
        )

        self.assertIsInstance(owner_token, uuid.UUID)

        self.assertIsInstance(
            intent.upload_owner_token,
            uuid.UUID,
        )

    def test_two_uploads_have_distinct_owner_tokens(self):
        first, first_token = register_active_upload(
            **self.make_registration()
        )

        second, second_token = register_active_upload(
            **self.make_registration()
        )

        self.assertNotEqual(first.pk, second.pk)
        self.assertNotEqual(first_token, second_token)

    def test_registration_does_not_create_recovery_lease(self):
        intent, _owner_token = register_active_upload(
            **self.make_registration()
        )

        self.assertIsNone(intent.lease_token)
        self.assertIsNone(intent.lease_expires_at)

    def test_registration_is_durable(self):
        intent, owner_token = register_active_upload(
            **self.make_registration()
        )

        stored = StorageUploadIntent.objects.get(
            pk=intent.pk
        )

        self.assertEqual(
            stored.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.ACTIVE,
        )

        self.assertEqual(
            stored.upload_owner_token,
            owner_token,
        )

    def test_registration_rejects_invalid_storage_path(self):
        from django.core.exceptions import SuspiciousFileOperation

        registration = self.make_registration()
        registration["file_name"] = "../outside.txt"

        with self.assertRaises(SuspiciousFileOperation):
            register_active_upload(**registration)

        self.assertFalse(
            StorageUploadIntent.objects.exists()
        )
