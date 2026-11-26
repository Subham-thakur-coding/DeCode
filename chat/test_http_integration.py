import json
import uuid

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import (
    Client,
    TransactionTestCase,
    override_settings,
)
from django.urls import reverse

from connections.models import Connection
from notifications.models import Notification

from media_security.lifecycle import ManagedMedia
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import reserve_upload, mark_stored
from media_security.storage import StoredMedia
from media_security.validators import validate_upload

from .models import Message, MessageAttachment
from .services import get_or_create_direct_conversation


User = get_user_model()


@override_settings(
    CHANNEL_LAYERS={
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        },
    },
)
class ChatHttpIntegrationTests(TransactionTestCase):

    def setUp(self):

        self.sender = User.objects.create_user(
            email="http-sender@example.com",
            password="TestPassword123!",
            first_name="Sender",
            is_email_verified=True,
        )

        self.recipient = User.objects.create_user(
            email="http-recipient@example.com",
            password="TestPassword123!",
            first_name="Recipient",
            is_email_verified=True,
        )

        self.outsider = User.objects.create_user(
            email="http-outsider@example.com",
            password="TestPassword123!",
            is_email_verified=True,
        )

        self.connection = Connection.objects.create(
            sender=self.sender,
            receiver=self.recipient,
            status=Connection.Status.ACCEPTED,
        )

        self.conversation, _ = (
            get_or_create_direct_conversation(
                self.sender,
                self.recipient,
            )
        )

        self.client.force_login(self.sender)

        self.upload_patch = patch(
            "chat.attachment_services.upload_managed_media",
            side_effect=self.fake_upload,
        )

        self.mock_upload = self.upload_patch.start()

        self.addCleanup(self.upload_patch.stop)

        self.storage_patch = patch(
            "chat.media_access.R2MediaStorage"
        )

        self.storage_factory = self.storage_patch.start()

        self.addCleanup(self.storage_patch.stop)

        self.storage = self.storage_factory.return_value

        self.storage.signed_download_url.return_value = (
            "https://example.invalid/authorized-download"
        )

    def fake_upload(self, owner, scope, upload):

        validated = validate_upload(upload, scope)

        reservation = reserve_upload(
            owner,
            scope,
            validated,
        )

        mark_stored(reservation.pk)

        return ManagedMedia(
            reservation_id=reservation.pk,
            media=StoredMedia(
                scope=scope,
                key=reservation.object_key,
                filename=validated.filename,
                content_type=validated.content_type,
                size=validated.size,
                sha256=validated.sha256,
                is_image=validated.is_image,
            ),
        )

    def upload_url(self):

        return reverse(
            "chat:api_upload_attachment",
            kwargs={
                "conversation_id": self.conversation.pk,
            },
        )

    def upload(
        self,
        *,
        filename="notes.txt",
        content=b"Integration test document",
        body="",
        client_id=None,
    ):

        return self.client.post(
            self.upload_url(),
            {
                "attachment": SimpleUploadedFile(
                    filename,
                    content,
                ),
                "body": body,
                "client_message_id": str(
                    client_id or uuid.uuid4()
                ),
            },
        )

    def attachment_url(self, name, attachment):

        return reverse(
            f"chat:{name}",
            kwargs={
                "attachment_id": attachment.pk,
            },
        )

    def create_attachment(self):

        response = self.upload()

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        return MessageAttachment.objects.get(
            message_id=response.json()["message"]["id"],
        )

    def warning_token(self, attachment):

        response = self.client.get(
            self.attachment_url(
                "api_attachment_warning",
                attachment,
            )
        )

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        return response.json()["warning_token"]

    def download(
        self,
        attachment,
        token,
        acknowledged=True,
    ):

        return self.client.post(
            self.attachment_url(
                "api_download_attachment",
                attachment,
            ),
            data=json.dumps({
                "acknowledged": acknowledged,
                "warning_token": token,
            }),
            content_type="application/json",
        )

    def test_actual_multipart_upload(self):

        response = self.upload(
            body="Project documentation"
        )

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        data = response.json()["message"]

        message = Message.objects.get(
            pk=data["id"]
        )

        self.assertTrue(message.has_attachment)
        self.assertEqual(
            message.body,
            "Project documentation",
        )

        self.assertEqual(
            message.attachments.count(),
            1,
        )

        self.assertEqual(
            len(data["attachments"]),
            1,
        )

        self.assertFalse(
            data["attachments"][0]["malware_scanned"]
        )

        self.assertNotIn(
            "object_key",
            data["attachments"][0],
        )

        self.assertNotIn(
            "download_url",
            data["attachments"][0],
        )

    def test_attachment_only_upload(self):

        attachment = self.create_attachment()

        self.assertEqual(
            attachment.message.body,
            "",
        )

        self.assertTrue(
            attachment.message.has_attachment
        )

    def test_direct_notification_created(self):

        attachment = self.create_attachment()

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.recipient,
                event_key=(
                    f"chat:direct:message:"
                    f"{attachment.message_id}"
                ),
            ).count(),
            1,
        )

    def test_sequential_retry_no_duplicate_notification(self):

        client_id = uuid.uuid4()

        first = self.upload(client_id=client_id)
        second = self.upload(client_id=client_id)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(
            first.json()["message"]["id"],
            second.json()["message"]["id"],
        )

        self.assertEqual(
            self.mock_upload.call_count,
            1,
        )

        message_id = first.json()["message"]["id"]

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.recipient,
                event_key=f"chat:direct:message:{message_id}",
            ).count(),
            1,
        )

    def test_outsider_upload_rejected(self):

        self.client.force_login(self.outsider)

        response = self.upload()

        self.assertEqual(response.status_code, 403)

        self.mock_upload.assert_not_called()

    def test_revoked_connection_upload_rejected(self):

        self.connection.delete()

        response = self.upload()

        self.assertEqual(response.status_code, 403)

        self.mock_upload.assert_not_called()

    def test_oversized_upload_rejected(self):

        response = self.upload(
            content=b"x" * 5000001,
        )

        self.assertEqual(response.status_code, 400)

        self.mock_upload.assert_not_called()

    def test_executable_upload_rejected(self):

        response = self.upload(
            filename="unsafe.exe",
            content=b"MZ",
        )

        self.assertEqual(response.status_code, 400)

        self.mock_upload.assert_not_called()

    def test_multiple_files_rejected(self):

        response = self.client.post(
            self.upload_url(),
            {
                "attachment": [
                    SimpleUploadedFile(
                        "first.txt",
                        b"first",
                    ),
                    SimpleUploadedFile(
                        "second.txt",
                        b"second",
                    ),
                ],
                "client_message_id": str(uuid.uuid4()),
            },
        )

        self.assertEqual(response.status_code, 400)

        self.mock_upload.assert_not_called()

    def test_upload_requires_csrf(self):

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.sender)

        response = client.post(
            self.upload_url(),
            {
                "attachment": SimpleUploadedFile(
                    "notes.txt",
                    b"CSRF test",
                ),
                "client_message_id": str(uuid.uuid4()),
            },
        )

        self.assertEqual(response.status_code, 403)

        self.mock_upload.assert_not_called()

    def test_recipient_acknowledged_download(self):

        attachment = self.create_attachment()

        self.client.force_login(self.recipient)

        token = self.warning_token(attachment)

        response = self.download(
            attachment,
            token,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "download_url",
            response.json(),
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

        self.storage.signed_download_url.assert_called_once()

    def test_download_without_acknowledgment(self):

        attachment = self.create_attachment()

        self.client.force_login(self.recipient)

        token = self.warning_token(attachment)

        response = self.download(
            attachment,
            token,
            acknowledged=False,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_revoked_connection_invalidates_download_access(self):

        attachment = self.create_attachment()

        self.client.force_login(self.recipient)

        token = self.warning_token(attachment)

        self.connection.delete()

        response = self.download(
            attachment,
            token,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_delete_for_everyone_revokes_download(self):

        attachment = self.create_attachment()

        self.client.force_login(self.recipient)

        token = self.warning_token(attachment)

        self.client.force_login(self.sender)

        response = self.client.post(
            reverse(
                "chat:api_delete_message",
                kwargs={
                    "conversation_id": self.conversation.pk,
                    "message_id": attachment.message_id,
                },
            ),
            data="{}",
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        attachment.refresh_from_db()

        self.assertIsNotNone(
            attachment.deleted_at
        )

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.CLEANUP,
        )

        self.client.force_login(self.recipient)

        response = self.download(
            attachment,
            token,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()
