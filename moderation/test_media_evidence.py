import io
import json
import uuid

from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TransactionTestCase

from chat.attachment_services import send_attachment_message
from chat.message_actions import delete_message_for_everyone
from chat.models import Conversation, ConversationMember
from community.models import CommunityPost, PostComment
from community.photo_access import authorize_public_photo
from community.post_services import create_community_post
from media_security.models import MediaReservation
from media_security.quotas import storage_usage
from media_security.storage import StoredMedia
from moderation.models import ModerationReport
from moderation.services import submit_report


class MediaModerationEvidenceTests(TransactionTestCase):

    def setUp(self):
        User = get_user_model()

        self.author = User.objects.create_user(
            email="media-report-author@example.invalid",
            password="TestPassword123!",
        )

        self.reporter = User.objects.create_user(
            email="media-report-user@example.invalid",
            password="TestPassword123!",
        )

        self.outsider = User.objects.create_user(
            email="media-report-outsider@example.invalid",
            password="TestPassword123!",
        )

        self.group = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Media evidence QA",
            created_by=self.author,
        )

        ConversationMember.objects.create(
            conversation=self.group,
            user=self.author,
            role=ConversationMember.Role.OWNER,
        )

        ConversationMember.objects.create(
            conversation=self.group,
            user=self.reporter,
        )

        storage_patch = patch(
            "media_security.lifecycle.R2MediaStorage"
        )

        self.storage = storage_patch.start()
        self.addCleanup(storage_patch.stop)

        def storage_for_scope(scope):
            storage = self.storage.return_value

            def upload(media, *, object_key=None):
                return StoredMedia(
                    scope=scope,
                    key=object_key,
                    filename=media.filename,
                    content_type=media.content_type,
                    size=media.size,
                    sha256=media.sha256,
                    is_image=media.is_image,
                )

            storage.upload.side_effect = upload
            return storage

        self.storage.side_effect = storage_for_scope

    def report(self, target_type, target_id, reporter=None):
        return submit_report(
            reporter=reporter or self.reporter,
            target_type=target_type,
            target_id=target_id,
            reason=ModerationReport.Reason.SPAM,
            description="Media evidence verification",
        )

    def evidence(self, report):
        return json.loads(report.evidence_snapshot)

    def photo_post(self):
        buffer = io.BytesIO()

        with Image.new("RGB", (32, 32), "blue") as image:
            image.save(buffer, format="PNG")

        return create_community_post(
            user=self.author,
            content="",
            uploads=[
                SimpleUploadedFile(
                    "photo.png",
                    buffer.getvalue(),
                    content_type="image/png",
                )
            ],
        )

    def attachment_message(self):
        message, created = send_attachment_message(
            self.group,
            self.author,
            SimpleUploadedFile(
                "notes.txt",
                b"Media moderation test",
            ),
            client_message_id=uuid.uuid4(),
        )

        self.assertTrue(created)
        return message

    def test_photo_only_report_contains_evidence(self):
        post = self.photo_post()
        photo = post.photos.get()

        evidence = self.evidence(
            self.report(ModerationReport.TargetType.POST, post.pk)
        )

        self.assertEqual(evidence["content"], "")
        self.assertEqual(len(evidence["photos"]), 1)
        self.assertEqual(
            evidence["photos"][0]["sha256"], photo.sha256
        )
        self.assertEqual(
            evidence["photos"][0]["id"], photo.pk
        )

    def test_gif_only_comment_report_contains_url(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="GIF evidence test",
        )

        comment = PostComment.objects.create(
            post=post,
            author=self.author,
            content="",
            gif_url="https://static.klipy.com/qa/test.gif",
        )

        evidence = self.evidence(
            self.report(
                ModerationReport.TargetType.COMMENT,
                comment.pk,
            )
        )

        self.assertEqual(evidence["content"], "")
        self.assertEqual(evidence["gif_url"], comment.gif_url)

    def test_attachment_only_report_contains_metadata(self):
        message = self.attachment_message()
        attachment = message.attachments.get()

        evidence = self.evidence(
            self.report(
                ModerationReport.TargetType.MESSAGE,
                message.pk,
            )
        )

        self.assertEqual(evidence["body"], "")
        self.assertEqual(len(evidence["attachments"]), 1)
        self.assertEqual(
            evidence["attachments"][0]["sha256"],
            attachment.sha256,
        )
        self.assertEqual(
            evidence["attachments"][0]["filename"],
            attachment.filename,
        )

    def test_private_attachment_report_rejects_outsider(self):
        message = self.attachment_message()

        with self.assertRaises(ValidationError):
            self.report(
                ModerationReport.TargetType.MESSAGE,
                message.pk,
                reporter=self.outsider,
            )

        self.assertFalse(ModerationReport.objects.exists())

    def test_evidence_contains_no_storage_access_information(self):
        message = self.attachment_message()

        evidence = self.evidence(
            self.report(
                ModerationReport.TargetType.MESSAGE,
                message.pk,
            )
        )

        self.assertEqual(
            set(evidence["attachments"][0]),
            {
                "id", "filename", "content_type",
                "size", "sha256",
            },
        )

    def test_evidence_survives_message_deletion(self):
        message = self.attachment_message()

        report = self.report(
            ModerationReport.TargetType.MESSAGE,
            message.pk,
        )

        original = report.evidence_snapshot
        before = storage_usage()

        delete_message_for_everyone(
            self.group,
            self.author,
            message.pk,
        )

        report.refresh_from_db()

        self.assertEqual(report.evidence_snapshot, original)
        self.assertEqual(storage_usage(), before)

        attachment = message.attachments.get()

        self.assertEqual(
            attachment.reservation.state,
            MediaReservation.State.CLEANUP,
        )

    def test_hidden_photo_denies_new_preview_without_releasing_quota(self):
        post = self.photo_post()
        photo = post.photos.get()
        before = storage_usage()

        CommunityPost.objects.filter(pk=post.pk).update(
            status=CommunityPost.Status.HIDDEN
        )

        with patch(
            "community.photo_access.R2MediaStorage"
        ) as storage:

            with self.assertRaises(Http404):
                authorize_public_photo(photo_id=photo.pk)

            storage.assert_not_called()

        photo.reservation.refresh_from_db()

        self.assertEqual(
            photo.reservation.state,
            MediaReservation.State.STORED,
        )

        self.assertEqual(storage_usage(), before)

    def test_hidden_gif_comment_cannot_be_reported_again(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="Hidden GIF test",
        )

        comment = PostComment.objects.create(
            post=post,
            author=self.author,
            content="",
            gif_url="https://static.klipy.com/qa/test.gif",
        )

        PostComment.objects.filter(pk=comment.pk).update(
            status=PostComment.Status.HIDDEN
        )

        with self.assertRaises(ValidationError):
            self.report(
                ModerationReport.TargetType.COMMENT,
                comment.pk,
            )

        self.assertFalse(ModerationReport.objects.exists())
