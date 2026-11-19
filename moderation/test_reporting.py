
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from chat.models import (
    Conversation,
    ConversationMember,
    Message,
)
from community.models import CommunityPost, PostComment
from connections.models import Connection
from moderation.models import ModerationReport
from moderation.services import submit_report
from projects.models import Project


User = get_user_model()


class ReportSubmissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.reporter = User.objects.create_user(
            email="reporter@example.com",
            password="TestPassword123!",
        )

        cls.other = User.objects.create_user(
            email="other@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="outsider@example.com",
            password="TestPassword123!",
        )

        cls.inactive = User.objects.create_user(
            email="inactive@example.com",
            password="TestPassword123!",
            is_active=False,
        )

        cls.post = CommunityPost.objects.create(
            author=cls.other,
            content="A community post for reporting.",
        )

        cls.comment = PostComment.objects.create(
            post=cls.post,
            author=cls.other,
            content="A comment for reporting.",
        )

        cls.project = Project.objects.create(
            owner=cls.other,
            title="Reportable Project",
            summary="A project used for moderation tests.",
            description="Project description.",
            status=Project.Status.RECRUITING,
            is_public=True,
        )

        # Direct conversations store users in ID order.
        low, high = sorted(
            [cls.reporter, cls.other],
            key=lambda user: user.pk,
        )

        # Create an accepted developer connection.
        # Connection.save() automatically calculates
        # user_low and user_high from sender/receiver.
        cls.connection = Connection.objects.create(
            sender=cls.reporter,
            receiver=cls.other,
            status=Connection.Status.ACCEPTED,
        )

        cls.conversation = Conversation.objects.create(
            conversation_type=Conversation.Type.DIRECT,
            created_by=cls.reporter,
            user_low=low,
            user_high=high,
        )

        ConversationMember.objects.create(
            conversation=cls.conversation,
            user=cls.reporter,
        )

        ConversationMember.objects.create(
            conversation=cls.conversation,
            user=cls.other,
        )

        cls.message = Message.objects.create(
            conversation=cls.conversation,
            sender=cls.other,
            body="A private message for reporting.",
        )

    def _report(self, target_type, target_id, **overrides):
        data = {
            "reporter": self.reporter,
            "target_type": target_type,
            "target_id": target_id,
            "reason": ModerationReport.Reason.SPAM,
            "description": "Please review this content.",
        }

        data.update(overrides)

        return submit_report(**data)

    def test_report_developer(self):
        report = self._report(
            ModerationReport.TargetType.USER,
            self.other.pk,
        )

        self.assertEqual(
            report.target_id,
            self.other.pk,
        )

    def test_cannot_report_own_account(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.USER,
                self.reporter.pk,
            )

    def test_report_community_post(self):
        report = self._report(
            ModerationReport.TargetType.POST,
            self.post.pk,
        )

        evidence = json.loads(
            report.evidence_snapshot
        )

        self.assertEqual(
            evidence["content"],
            self.post.content,
        )

    def test_cannot_report_hidden_post(self):
        self.post.status = CommunityPost.Status.HIDDEN
        self.post.save()

        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                self.post.pk,
            )

    def test_report_comment(self):
        report = self._report(
            ModerationReport.TargetType.COMMENT,
            self.comment.pk,
        )

        self.assertEqual(
            report.target_id,
            self.comment.pk,
        )

    def test_report_project(self):
        report = self._report(
            ModerationReport.TargetType.PROJECT,
            self.project.pk,
        )

        self.assertEqual(
            report.target_id,
            self.project.pk,
        )

    def test_cannot_report_private_project(self):
        self.project.is_public = False
        self.project.save()

        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.PROJECT,
                self.project.pk,
            )

    def test_report_accessible_private_message(self):
        report = self._report(
            ModerationReport.TargetType.MESSAGE,
            self.message.pk,
        )

        evidence = json.loads(
            report.evidence_snapshot
        )

        self.assertEqual(
            evidence["body"],
            self.message.body,
        )

        self.assertEqual(
            evidence["conversation_id"],
            self.conversation.pk,
        )

    def test_outsider_cannot_report_private_message(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.MESSAGE,
                self.message.pk,
                reporter=self.outsider,
            )

    def test_private_message_requires_active_connection(self):
        self.connection.status = Connection.Status.PENDING
        self.connection.save()

        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.MESSAGE,
                self.message.pk,
            )

    def test_inactive_user_cannot_report(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                self.post.pk,
                reporter=self.inactive,
            )

    def test_invalid_reason_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                self.post.pk,
                reason="INVALID",
            )

    def test_invalid_target_type_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                "INVALID",
                self.post.pk,
            )

    def test_missing_target_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                999999999,
            )

    def test_zero_target_id_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                0,
            )

    def test_boolean_target_id_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                True,
            )

    def test_description_length_rejected(self):
        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.POST,
                self.post.pk,
                description="x" * 2001,
            )

    def test_description_is_trimmed(self):
        report = self._report(
            ModerationReport.TargetType.POST,
            self.post.pk,
            description="  Report details  ",
        )

        self.assertEqual(
            report.description,
            "Report details",
        )

    def test_evidence_is_preserved_after_post_edit(self):
        report = self._report(
            ModerationReport.TargetType.POST,
            self.post.pk,
        )

        original = json.loads(
            report.evidence_snapshot
        )["content"]

        self.post.content = "Updated content."
        self.post.save()

        self.assertEqual(
            json.loads(
                report.evidence_snapshot
            )["content"],
            original,
        )

    def test_failed_report_does_not_create_record(self):
        before = ModerationReport.objects.count()

        with self.assertRaises(ValidationError):
            self._report(
                ModerationReport.TargetType.MESSAGE,
                self.message.pk,
                reporter=self.outsider,
            )

        self.assertEqual(
            ModerationReport.objects.count(),
            before,
        )
