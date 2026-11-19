
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from moderation.models import AccountRestriction

from .models import Connection
from .services import (
    accept_connection_request,
    are_connected,
    cancel_connection_request,
    get_connection,
    reject_connection_request,
    remove_connection,
    send_connection_request,
)


User = get_user_model()


class ConnectionAccountRestrictionTests(TestCase):
    """
    Security regression tests for PLATFORM restrictions
    on developer connection operations.
    """

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="restriction-alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )
        cls.bob = User.objects.create_user(
            email="restriction-bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )
        cls.charlie = User.objects.create_user(
            email="restriction-charlie@example.com",
            password="TestPassword123!",
            first_name="Charlie",
        )
        cls.moderator = User.objects.create_user(
            email="restriction-moderator@example.com",
            password="TestPassword123!",
            first_name="Moderator",
        )

    def restrict(
        self,
        user=None,
        restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        *,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user or self.alice,
            restriction_type=restriction_type,
            reason="Automated connection security test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.moderator if revoked else None,
        )

    def make_pending(self):
        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )
        self.assertEqual(result, "sent")
        return connection

    def make_accepted(self):
        connection = self.make_pending()
        accept_connection_request(connection, self.bob)
        return connection

    def test_platform_restriction_blocks_sending_request(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            send_connection_request(self.alice, self.bob)

        self.assertFalse(Connection.objects.exists())

    def test_platform_restriction_blocks_reverse_request(self):
        self.restrict(user=self.bob)

        with self.assertRaises(ValidationError):
            send_connection_request(self.bob, self.alice)

        self.assertFalse(Connection.objects.exists())

    def test_platform_restriction_blocks_accepting_request(self):
        connection = self.make_pending()
        self.restrict(user=self.bob)

        with self.assertRaises(ValidationError):
            accept_connection_request(connection, self.bob)

        connection.refresh_from_db()
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_platform_restriction_blocks_rejecting_request(self):
        connection = self.make_pending()
        self.restrict(user=self.bob)

        with self.assertRaises(ValidationError):
            reject_connection_request(connection, self.bob)

        connection.refresh_from_db()
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_platform_restriction_blocks_cancelling_request(self):
        connection = self.make_pending()
        self.restrict()

        with self.assertRaises(ValidationError):
            cancel_connection_request(connection, self.alice)

        self.assertTrue(
            Connection.objects.filter(pk=connection.pk).exists()
        )

    def test_platform_restriction_blocks_removing_connection(self):
        connection = self.make_accepted()
        self.restrict()

        with self.assertRaises(ValidationError):
            remove_connection(connection, self.alice)

        self.assertTrue(
            Connection.objects.filter(pk=connection.pk).exists()
        )

        self.assertTrue(
            are_connected(self.alice, self.bob)
        )

    def test_platform_restriction_blocks_other_participant_removal(self):
        connection = self.make_accepted()
        self.restrict(user=self.bob)

        with self.assertRaises(ValidationError):
            remove_connection(connection, self.bob)

        self.assertTrue(
            Connection.objects.filter(pk=connection.pk).exists()
        )

    def test_restricted_user_can_read_existing_connection(self):
        connection = self.make_accepted()
        self.restrict()

        found = get_connection(self.alice, self.bob)

        self.assertIsNotNone(found)
        self.assertEqual(found.pk, connection.pk)
        self.assertTrue(are_connected(self.alice, self.bob))

    def test_restricted_user_can_view_connections_dashboard(self):
        self.make_accepted()
        self.restrict()

        self.client.force_login(self.alice)

        response = self.client.get(
            reverse("connections:dashboard")
        )

        self.assertEqual(response.status_code, 200)

    def test_expired_platform_restriction_allows_request(self):
        self.restrict(
            expires_at=timezone.now() - timedelta(minutes=5)
        )

        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_revoked_platform_restriction_allows_request(self):
        self.restrict(revoked=True)

        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_chat_restriction_does_not_block_request(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.CHAT
        )

        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_community_restriction_does_not_block_request(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY
        )

        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_projects_restriction_does_not_block_request(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PROJECTS
        )

        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_unrestricted_user_can_send_request(self):
        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertTrue(
            Connection.objects.filter(pk=connection.pk).exists()
        )

    def test_unrestricted_recipient_can_accept_request(self):
        connection = self.make_pending()

        accepted = accept_connection_request(
            connection,
            self.bob,
        )

        self.assertEqual(
            accepted.status,
            Connection.Status.ACCEPTED,
        )

    def test_unrestricted_recipient_can_reject_request(self):
        connection = self.make_pending()

        rejected = reject_connection_request(
            connection,
            self.bob,
        )

        self.assertEqual(
            rejected.status,
            Connection.Status.REJECTED,
        )

    def test_unrestricted_sender_can_cancel_request(self):
        connection = self.make_pending()

        cancel_connection_request(connection, self.alice)

        self.assertFalse(
            Connection.objects.filter(pk=connection.pk).exists()
        )

    def test_unrestricted_participant_can_remove_connection(self):
        connection = self.make_accepted()

        remove_connection(connection, self.alice)

        self.assertFalse(
            Connection.objects.filter(pk=connection.pk).exists()
        )

    def test_restricted_sender_cannot_resend_rejected_request(self):
        connection = self.make_pending()

        reject_connection_request(connection, self.bob)

        self.restrict()

        with self.assertRaises(ValidationError):
            send_connection_request(self.alice, self.bob)

        connection.refresh_from_db()

        self.assertEqual(
            connection.status,
            Connection.Status.REJECTED,
        )

    def test_restriction_does_not_delete_existing_connections(self):
        connection = self.make_accepted()

        self.restrict()
        self.restrict(
            user=self.bob,
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        self.assertTrue(
            Connection.objects.filter(
                pk=connection.pk,
                status=Connection.Status.ACCEPTED,
            ).exists()
        )

        self.assertTrue(are_connected(self.alice, self.bob))
