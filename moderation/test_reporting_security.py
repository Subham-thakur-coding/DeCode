
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.test import TestCase

from chat.models import (
    Conversation,
    ConversationMember,
    Message,
)
from chat.services import (
    can_access_conversation,
    remove_group_member,
)
from moderation.models import ModerationReport
from moderation.services import submit_report


User = get_user_model()


class ChatReportingSecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="group-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="group-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="group-outsider@example.com",
            password="TestPassword123!",
        )

        cls.inactive = User.objects.create_user(
            email="group-inactive@example.com",
            password="TestPassword123!",
            is_active=False,
        )

        cls.group = Conversation.objects.create(
            conversation_type=Conversation.Type.GROUP,
            title="Moderation Security Group",
            created_by=cls.owner,
        )

        ConversationMember.objects.create(
            conversation=cls.group,
            user=cls.owner,
            role=ConversationMember.Role.OWNER,
        )

        ConversationMember.objects.create(
            conversation=cls.group,
            user=cls.member,
            role=ConversationMember.Role.MEMBER,
        )

        cls.message = Message.objects.create(
            conversation=cls.group,
            sender=cls.owner,
            body="A group message requiring review.",
        )

        cls.other_message = Message.objects.create(
            conversation=cls.group,
            sender=cls.owner,
            body="Unrelated private group content.",
        )

    def _report(self, reporter, message=None):
        return submit_report(
            reporter=reporter,
            target_type=ModerationReport.TargetType.MESSAGE,
            target_id=(
                message.pk if message is not None
                else self.message.pk
            ),
            reason=ModerationReport.Reason.HARASSMENT,
            description="Please review this message.",
        )

    def test_owner_can_report_group_message(self):
        report = self._report(self.owner)

        self.assertEqual(
            report.target_id,
            self.message.pk,
        )

    def test_member_can_report_group_message(self):
        report = self._report(self.member)

        self.assertEqual(
            report.reporter_id,
            self.member.pk,
        )

    def test_outsider_cannot_report_group_message(self):
        with self.assertRaises(ValidationError):
            self._report(self.outsider)

    def test_inactive_user_cannot_report_group_message(self):
        with self.assertRaises(ValidationError):
            self._report(self.inactive)

    def test_anonymous_user_cannot_report_group_message(self):
        with self.assertRaises(ValidationError):
            self._report(AnonymousUser())

    def test_removed_member_cannot_report_group_message(self):
        removed = remove_group_member(
            self.group,
            self.owner,
            self.member,
        )

        self.assertTrue(removed)

        with self.assertRaises(ValidationError):
            self._report(self.member)

    def test_group_reporting_matches_chat_access(self):
        self.assertTrue(
            can_access_conversation(
                self.group,
                self.member,
            )
        )

        report = self._report(self.member)

        self.assertEqual(
            report.target_id,
            self.message.pk,
        )

    def test_evidence_contains_only_reported_message(self):
        report = self._report(self.member)

        evidence = json.loads(
            report.evidence_snapshot
        )

        self.assertEqual(
            evidence["body"],
            self.message.body,
        )

        self.assertNotIn(
            self.other_message.body,
            report.evidence_snapshot,
        )

    def test_evidence_preserves_original_message(self):
        report = self._report(self.member)

        original = json.loads(
            report.evidence_snapshot
        )["body"]

        Message.objects.filter(
            pk=self.message.pk,
        ).update(
            body="Edited message content.",
        )

        self.assertEqual(
            json.loads(
                report.evidence_snapshot
            )["body"],
            original,
        )

    def test_failed_report_creates_no_record(self):
        before = ModerationReport.objects.count()

        with self.assertRaises(ValidationError):
            self._report(self.outsider)

        self.assertEqual(
            ModerationReport.objects.count(),
            before,
        )

    def test_group_member_can_report_existing_history(self):
        """
        Matches current Module 8 behavior:
        membership permits access to existing group history.
        """
        report = self._report(self.member)

        self.assertEqual(
            report.target_id,
            self.message.pk,
        )
