import json

from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, RequestFactory

from media_security.models import (
    MediaReservation,
    MediaRequestBudget,
)
from media_security.request_budget import (
    CLASS_B_CLEANUP_RESERVE,
    MONTHLY_CLASS_B_LIMIT,
    current_budget_month,
    inspect_request_budget,
)
from media_security.policy import CHAT
from media_security.quotas import (
    reserve_upload,
    mark_stored,
    mark_cleanup_required,
)
from media_security.validators import validate_upload

from . import api_views
from . import test_message_actions
from .models import (
    ConversationMember,
    Message,
    MessageAttachment,
)
from .message_actions import delete_message_for_everyone


class MediaApiTests(TransactionTestCase):

    def setUp(self):

        test_message_actions.MessageActionTests.setUp(self)

        self.factory = RequestFactory()

        media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"Download authorization test",
            ),
            CHAT,
        )

        reservation = reserve_upload(
            self.sender,
            CHAT,
            media,
        )

        mark_stored(reservation.pk)

        reservation.refresh_from_db()

        self.message = Message.objects.create(
            conversation=self.conversation,
            sender=self.sender,
            body="",
            has_attachment=True,
        )

        self.attachment = MessageAttachment.objects.create(
            message=self.message,
            reservation=reservation,
            filename=media.filename,
            size=media.size,
            sha256=media.sha256,
            content_type=media.content_type,
            is_image=media.is_image,
        )

        self.storage_patch = patch(
            "chat.media_access.R2MediaStorage"
        )

        self.storage_factory = self.storage_patch.start()

        self.addCleanup(
            self.storage_patch.stop
        )

        self.storage = self.storage_factory.return_value

        self.storage.signed_download_url.return_value = (
            "https://example.invalid/test-download"
        )

    def request(
        self,
        view,
        user,
        *,
        method="GET",
        payload=None,
        csrf_bypass=True,
        **kwargs,
    ):

        if method == "POST":

            request = self.factory.post(
                "/test/",
                data=json.dumps(payload or {}),
                content_type="application/json",
            )

        else:

            request = self.factory.get(
                "/test/"
            )

        request.user = user

        request._dont_enforce_csrf_checks = csrf_bypass

        return view(
            request,
            **kwargs,
        )

    def warning(self, user):

        return self.request(
            api_views.attachment_warning,
            user,
            attachment_id=self.attachment.pk,
        )

    def token(self, user):

        response = self.warning(user)

        self.assertEqual(
            response.status_code,
            200,
        )

        return json.loads(
            response.content
        )["warning_token"]

    def download(self, user, token, acknowledged=True):

        return self.request(
            api_views.download_attachment,
            user,
            method="POST",
            payload={
                "acknowledged": acknowledged,
                "warning_token": token,
            },
            attachment_id=self.attachment.pk,
        )

    def test_member_receives_warning(self):

        response = self.warning(self.member)

        self.assertEqual(response.status_code, 200)

        data = json.loads(response.content)

        self.assertFalse(data["malware_scanned"])
        self.assertTrue(data["acknowledgment_required"])
        self.assertNotIn("download_url", data)
        self.assertNotIn("object_key", data)

        self.storage_factory.assert_not_called()

    def test_anonymous_user_rejected(self):

        response = self.warning(
            AnonymousUser()
        )

        self.assertEqual(response.status_code, 401)

    def test_outsider_warning_rejected(self):

        response = self.warning(self.outsider)

        self.assertEqual(response.status_code, 403)

    def test_acknowledged_download_authorized(self):

        response = self.download(
            self.member,
            self.token(self.member),
        )

        self.assertEqual(response.status_code, 200)

        self.storage.signed_download_url.assert_called_once_with(
            self.attachment.reservation.object_key,
            self.attachment.filename,
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

    def test_unacknowledged_download_rejected(self):

        response = self.download(
            self.member,
            self.token(self.member),
            False,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_string_acknowledgment_rejected(self):

        response = self.download(
            self.member,
            self.token(self.member),
            "true",
        )

        self.assertEqual(response.status_code, 403)

    def test_missing_token_rejected(self):

        response = self.download(
            self.member,
            "",
        )

        self.assertEqual(response.status_code, 403)

    def test_tampered_token_rejected(self):

        response = self.download(
            self.member,
            self.token(self.member) + "tampered",
        )

        self.assertEqual(response.status_code, 403)

    def test_other_user_token_rejected(self):

        response = self.download(
            self.member,
            self.token(self.sender),
        )

        self.assertEqual(response.status_code, 403)

    def test_expired_token_rejected(self):

        from django.core.signing import SignatureExpired

        token = self.token(self.member)

        with patch(
            "chat.media_access.signing.loads",
            side_effect=SignatureExpired("Expired"),
        ):

            response = self.download(
                self.member,
                token,
            )

        self.assertEqual(response.status_code, 403)

    def test_removed_member_cannot_download(self):

        token = self.token(self.member)

        ConversationMember.objects.filter(
            conversation=self.conversation,
            user=self.member,
        ).delete()

        response = self.download(
            self.member,
            token,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_deleted_attachment_cannot_download(self):

        token = self.token(self.member)

        delete_message_for_everyone(
            self.conversation,
            self.sender,
            self.message.pk,
        )

        response = self.download(
            self.member,
            token,
        )

        self.assertEqual(response.status_code, 403)

    def test_cleanup_reservation_cannot_download(self):

        token = self.token(self.member)

        mark_cleanup_required(
            self.attachment.reservation_id
        )

        response = self.download(
            self.member,
            token,
        )

        self.assertEqual(response.status_code, 403)

    def test_document_preview_rejected(self):

        response = self.request(
            api_views.preview_attachment,
            self.member,
            attachment_id=self.attachment.pk,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_download_get_method_rejected(self):

        response = self.request(
            api_views.download_attachment,
            self.member,
            attachment_id=self.attachment.pk,
        )

        self.assertEqual(response.status_code, 405)

    def test_download_requires_csrf(self):

        response = self.request(
            api_views.download_attachment,
            self.member,
            method="POST",
            csrf_bypass=False,
            payload={
                "acknowledged": True,
                "warning_token": self.token(self.member),
            },
            attachment_id=self.attachment.pk,
        )

        self.assertEqual(response.status_code, 403)

        self.storage_factory.assert_not_called()

    def test_sender_edit_endpoint(self):

        response = self.request(
            api_views.update_message,
            self.sender,
            method="POST",
            payload={"body": "Updated text"},
            conversation_id=self.conversation.pk,
            message_id=self.original.pk,
        )

        self.assertEqual(response.status_code, 200)

        self.original.refresh_from_db()

        self.assertEqual(
            self.original.body,
            "Updated text",
        )

    def test_other_member_edit_rejected(self):

        response = self.request(
            api_views.update_message,
            self.member,
            method="POST",
            payload={"body": "Unauthorized"},
            conversation_id=self.conversation.pk,
            message_id=self.original.pk,
        )

        self.assertEqual(response.status_code, 400)

        self.original.refresh_from_db()

        self.assertEqual(
            self.original.body,
            "Original message",
        )

    def test_delete_endpoint_removes_content(self):

        response = self.request(
            api_views.remove_message,
            self.sender,
            method="POST",
            conversation_id=self.conversation.pk,
            message_id=self.message.pk,
        )

        self.assertEqual(response.status_code, 200)

        data = json.loads(
            response.content
        )["message"]

        self.assertTrue(data["is_deleted"])
        self.assertEqual(data["body"], "")
        self.assertEqual(data["attachments"], [])

    def test_reply_endpoint(self):

        response = self.request(
            api_views.reply_message,
            self.member,
            method="POST",
            payload={
                "body": "API reply",
                "reply_to_id": self.original.pk,
            },
            conversation_id=self.conversation.pk,
        )

        self.assertEqual(response.status_code, 201)

        data = json.loads(
            response.content
        )["message"]

        self.assertEqual(
            data["reply_to_id"],
            self.original.pk,
        )


    def test_successful_download_consumes_request_budget(self):

        response = self.download(
            self.member,
            self.token(self.member),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            1,
        )

    def test_exhausted_budget_blocks_signed_download(self):

        MediaRequestBudget.objects.create(
            month=current_budget_month(),
            class_b_units=(
                MONTHLY_CLASS_B_LIMIT
                - CLASS_B_CLEANUP_RESERVE
            ),
        )

        response = self.download(
            self.member,
            self.token(self.member),
        )

        self.assertEqual(response.status_code, 503)

        self.storage_factory.assert_not_called()

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            MONTHLY_CLASS_B_LIMIT
            - CLASS_B_CLEANUP_RESERVE,
        )

    def test_rejected_download_does_not_consume_budget(self):

        response = self.download(
            self.member,
            self.token(self.member),
            False,
        )

        self.assertEqual(response.status_code, 403)

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            0,
        )

        self.storage_factory.assert_not_called()

    def test_failed_signed_download_retains_consumed_budget(self):

        from media_security.exceptions import MediaStorageError

        self.storage.signed_download_url.side_effect = (
            MediaStorageError("Simulated signing failure")
        )

        response = self.download(
            self.member,
            self.token(self.member),
        )

        self.assertEqual(response.status_code, 503)

        self.assertEqual(
            inspect_request_budget()["class_b_used"],
            1,
        )
