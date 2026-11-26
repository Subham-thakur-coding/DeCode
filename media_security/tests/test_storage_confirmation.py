from unittest.mock import patch

from botocore.exceptions import ClientError

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from media_security.exceptions import MediaStorageError
from media_security.policy import CHAT
from media_security.storage import R2MediaStorage
from media_security.validators import validate_upload


class StorageConfirmationTests(SimpleTestCase):

    def setUp(self):
        environment = patch.dict(
            "os.environ",
            {
                "DECODE_R2_ACCOUNT_ID": "a" * 32,
                "DECODE_R2_CHAT_BUCKET":
                    "decode-chat-media",
                "DECODE_R2_CHAT_ACCESS_KEY_ID":
                    "test-key",
                "DECODE_R2_CHAT_SECRET_ACCESS_KEY":
                    "test-secret",
            },
            clear=True,
        )

        environment.start()
        self.addCleanup(environment.stop)

        client_patch = patch(
            "media_security.storage.boto3.client"
        )

        self.factory = client_patch.start()
        self.addCleanup(client_patch.stop)

        self.client = self.factory.return_value
        self.storage = R2MediaStorage(CHAT)

        self.key = (
            "chat/" + "a" * 32 + ".txt"
        )

    def test_reserved_key_is_preserved(self):
        media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"test",
            ),
            CHAT,
        )

        result = self.storage.upload(
            media,
            object_key=self.key,
        )

        self.assertEqual(result.key, self.key)

        self.assertEqual(
            self.client.put_object.call_args.kwargs[
                "Key"
            ],
            self.key,
        )

    def test_reserved_key_extension_mismatch(self):
        media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"test",
            ),
            CHAT,
        )

        with self.assertRaises(MediaStorageError):
            self.storage.upload(
                media,
                object_key=(
                    "chat/" + "a" * 32 + ".pdf"
                ),
            )

        self.client.put_object.assert_not_called()

    def test_deleted_object_confirmed(self):
        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "404"}},
            "HeadObject",
        )

        self.assertTrue(
            self.storage.confirm_deleted(self.key)
        )

    def test_existing_object_not_confirmed(self):
        self.assertFalse(
            self.storage.confirm_deleted(self.key)
        )

    def test_access_denied_not_treated_as_deleted(self):
        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied"}},
            "HeadObject",
        )

        with self.assertRaises(MediaStorageError):
            self.storage.confirm_deleted(self.key)
