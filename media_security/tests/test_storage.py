from unittest.mock import patch
from dataclasses import replace

from botocore.exceptions import ClientError

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from media_security.exceptions import MediaStorageError
from media_security.policy import CHAT, COMMUNITY
from media_security.storage import R2MediaStorage
from media_security.validators import validate_upload


class R2StorageTests(SimpleTestCase):

    def setUp(self):
        self.environment = patch.dict(
            "os.environ",
            {
                "DECODE_R2_ACCOUNT_ID": "a" * 32,
                "DECODE_R2_CHAT_BUCKET":
                    "decode-chat-media",
                "DECODE_R2_CHAT_ACCESS_KEY_ID":
                    "test-chat-key",
                "DECODE_R2_CHAT_SECRET_ACCESS_KEY":
                    "test-chat-secret",
                "DECODE_R2_COMMUNITY_BUCKET":
                    "decode-community-media",
                "DECODE_R2_COMMUNITY_ACCESS_KEY_ID":
                    "test-community-key",
                "DECODE_R2_COMMUNITY_SECRET_ACCESS_KEY":
                    "test-community-secret",
            },
            clear=True,
        )

        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.client_patch = patch(
            "media_security.storage.boto3.client"
        )

        self.factory = self.client_patch.start()
        self.addCleanup(self.client_patch.stop)

        self.client = self.factory.return_value

        self.media = validate_upload(
            SimpleUploadedFile(
                "notes.txt", b"DeCode test"
            ),
            CHAT,
        )

    def test_chat_bucket(self):
        storage = R2MediaStorage(CHAT)
        self.assertEqual(
            storage.bucket, "decode-chat-media"
        )

    def test_community_bucket(self):
        storage = R2MediaStorage(COMMUNITY)
        self.assertEqual(
            storage.bucket, "decode-community-media"
        )

    def test_credentials_are_scope_specific(self):
        R2MediaStorage(CHAT)
        self.assertEqual(
            self.factory.call_args.kwargs[
                "aws_access_key_id"
            ],
            "test-chat-key",
        )

        R2MediaStorage(COMMUNITY)
        self.assertEqual(
            self.factory.call_args.kwargs[
                "aws_access_key_id"
            ],
            "test-community-key",
        )

    def test_random_storage_key(self):
        storage = R2MediaStorage(CHAT)

        first = storage.upload(self.media)
        second = storage.upload(self.media)

        self.assertNotEqual(first.key, second.key)

        self.assertRegex(
            first.key,
            r"^chat/[a-f0-9]{32}[.]txt$",
        )

    def test_private_upload_configuration(self):
        storage = R2MediaStorage(CHAT)
        storage.upload(self.media)

        arguments = (
            self.client.put_object.call_args.kwargs
        )

        self.assertEqual(
            arguments["CacheControl"],
            "private, no-store",
        )

        self.assertNotIn("ACL", arguments)

    def test_community_rejects_documents(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(COMMUNITY).upload(
                self.media
            )

        self.client.put_object.assert_not_called()

    def test_tampered_hash_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).upload(
                replace(
                    self.media,
                    sha256="0" * 64,
                )
            )

        self.client.put_object.assert_not_called()

    def test_tampered_size_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).upload(
                replace(self.media, size=999)
            )

    def test_unvalidated_object_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).upload(b"raw data")

    def test_cross_scope_key_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).delete(
                "community/" + "a" * 32 + ".webp"
            )

        self.client.delete_object.assert_not_called()

    def test_invalid_key_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).delete(
                "../../other-file.txt"
            )

    def test_delete_object(self):
        storage = R2MediaStorage(CHAT)

        key = "chat/" + "a" * 32 + ".txt"

        storage.delete(key)

        self.client.delete_object.assert_called_once_with(
            Bucket="decode-chat-media",
            Key=key,
        )

    def test_signed_download_expiration(self):
        storage = R2MediaStorage(CHAT)

        storage.signed_download_url(
            "chat/" + "a" * 32 + ".txt",
            "notes.txt",
        )

        arguments = (
            self.client.generate_presigned_url
            .call_args.kwargs
        )

        self.assertEqual(
            arguments["ExpiresIn"], 60
        )

        self.assertEqual(
            arguments["Params"]["ResponseContentType"],
            "application/octet-stream",
        )

    def test_document_preview_rejected(self):
        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).signed_image_url(
                "chat/" + "a" * 32 + ".pdf"
            )

    def test_image_preview(self):
        storage = R2MediaStorage(COMMUNITY)

        storage.signed_image_url(
            "community/" + "a" * 32 + ".webp"
        )

        arguments = (
            self.client.generate_presigned_url
            .call_args.kwargs
        )

        self.assertEqual(
            arguments["Params"]["ResponseContentType"],
            "image/webp",
        )

    def test_storage_failure_is_handled(self):
        self.client.put_object.side_effect = ClientError(
            {
                "Error": {
                    "Code": "ServiceUnavailable",
                    "Message": "Internal test error",
                }
            },
            "PutObject",
        )

        with self.assertRaises(MediaStorageError):
            R2MediaStorage(CHAT).upload(self.media)

    def test_missing_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "DECODE_R2_CHAT_SECRET_ACCESS_KEY": ""
            },
        ):
            with self.assertRaises(MediaStorageError):
                R2MediaStorage(CHAT)

    def test_unexpected_bucket_rejected(self):
        with patch.dict(
            "os.environ",
            {
                "DECODE_R2_CHAT_BUCKET": "wifi-media"
            },
        ):
            with self.assertRaises(MediaStorageError):
                R2MediaStorage(CHAT)
