
"""
DeCode durable workspace upload ownership contract.

Verifies that upload ownership is represented independently
from recovery lease ownership.

Legacy and unclassified upload intents must remain UNKNOWN.
A missing upload owner token must not be mistaken for an
active or safely released upload.

These tests do not perform physical storage deletion.
"""

import uuid

from django.test import TransactionTestCase

from workspace.storage_upload_models import StorageUploadIntent


class StorageUploadOwnershipContractTests(TransactionTestCase):

    def make_intent(self, **overrides):
        values = {
            "storage_backend": (
                StorageUploadIntent.StorageBackend.LOCAL
            ),
            "storage_identity": "v1:test-storage-identity",
            "file_name": (
                f"projects/1/resources/{uuid.uuid4().hex}.txt"
            ),
            "status": StorageUploadIntent.Status.REGISTERED,
        }

        values.update(overrides)

        return StorageUploadIntent.objects.create(**values)

    def test_upload_intent_has_distinct_owner_token(self):
        intent = self.make_intent()

        self.assertTrue(
            hasattr(intent, "upload_owner_token"),
            "Upload intents require an ownership token "
            "separate from recovery leases.",
        )

    def test_upload_intent_has_owner_state(self):
        intent = self.make_intent()

        self.assertTrue(
            hasattr(intent, "upload_owner_state"),
            "Upload intents require an explicit owner state.",
        )

    def test_unknown_intent_has_no_assumed_owner(self):
        intent = self.make_intent()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.UNKNOWN,
        )

        self.assertIsNone(intent.upload_owner_token)

        self.assertIsNone(intent.lease_token)

    def test_active_owner_token_is_distinct_from_recovery_token(self):
        upload_token = uuid.uuid4()
        recovery_token = uuid.uuid4()

        intent = self.make_intent(
            upload_owner_state=(
                StorageUploadIntent.UploadOwnerState.ACTIVE
            ),
            upload_owner_token=upload_token,
            lease_token=recovery_token,
        )

        self.assertEqual(
            intent.upload_owner_token,
            upload_token,
        )

        self.assertEqual(
            intent.lease_token,
            recovery_token,
        )

        self.assertNotEqual(
            intent.upload_owner_token,
            intent.lease_token,
        )

    def test_upload_ownership_is_not_inferred_from_age(self):
        intent = self.make_intent()

        self.assertEqual(
            intent.upload_owner_state,
            StorageUploadIntent.UploadOwnerState.UNKNOWN,
        )

        self.assertIsNone(intent.upload_owner_token)

    def test_owner_state_choices_are_explicit(self):
        states = {
            value
            for value, _label in (
                StorageUploadIntent.UploadOwnerState.choices
            )
        }

        self.assertEqual(
            states,
            {
                "UNKNOWN",
                "ACTIVE",
                "RELEASED",
                "FENCED",
            },
        )
