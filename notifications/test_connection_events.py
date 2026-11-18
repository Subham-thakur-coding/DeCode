
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase

from connections.models import Connection
from connections.services import (
    accept_connection_request,
    send_connection_request,
)

from .models import Notification


User = get_user_model()


class ConnectionNotificationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="connection-notif-alice@example.com",
            password="TestPassword123!",
        )
        cls.bob = User.objects.create_user(
            email="connection-notif-bob@example.com",
            password="TestPassword123!",
        )

    def _send(self, sender=None, receiver=None):
        sender = sender or self.alice
        receiver = receiver or self.bob

        with self.captureOnCommitCallbacks(execute=True):
            return send_connection_request(sender, receiver)

    def _accept(self, connection, user=None):
        user = user or self.bob

        with self.captureOnCommitCallbacks(execute=True):
            return accept_connection_request(connection, user)

    def test_new_request_notifies_receiver(self):
        connection, result = self._send()

        self.assertEqual(result, "sent")
        self.assertEqual(connection.status, Connection.Status.PENDING)

        notification = Notification.objects.get(
            recipient=self.bob,
            notification_type=Notification.Type.CONNECTION_REQUEST,
        )

        self.assertEqual(notification.actor, self.alice)
        self.assertEqual(notification.target_url, "/connections/")
        self.assertFalse(notification.is_read)

    def test_request_does_not_notify_sender(self):
        self._send()

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.alice,
            ).exists()
        )

    def test_acceptance_notifies_original_sender(self):
        connection, _ = self._send()
        self._accept(connection)

        notification = Notification.objects.get(
            recipient=self.alice,
            notification_type=Notification.Type.CONNECTION_ACCEPTED,
        )

        self.assertEqual(notification.actor, self.bob)
        self.assertEqual(notification.target_url, "/connections/")

    def test_acceptance_does_not_notify_accepting_user(self):
        connection, _ = self._send()
        self._accept(connection)

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.bob,
            ).count(),
            1,
        )

    def test_duplicate_pending_request_creates_no_new_notification(self):
        self._send()

        with self.assertRaises(ValidationError):
            self._send()

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.bob,
                notification_type=Notification.Type.CONNECTION_REQUEST,
            ).count(),
            1,
        )

    def test_rejected_request_can_generate_new_notification(self):
        connection, _ = self._send()

        connection.status = Connection.Status.REJECTED
        connection.save(update_fields=["status", "updated_at"])

        self._send()

        self.assertEqual(
            Notification.objects.filter(
                recipient=self.bob,
                notification_type=Notification.Type.CONNECTION_REQUEST,
            ).count(),
            2,
        )

    def test_reverse_direction_resubmission_notifies_new_receiver(self):
        connection, _ = self._send()

        connection.status = Connection.Status.REJECTED
        connection.save(update_fields=["status", "updated_at"])

        self._send(sender=self.bob, receiver=self.alice)

        notification = Notification.objects.get(
            recipient=self.alice,
            notification_type=Notification.Type.CONNECTION_REQUEST,
        )

        self.assertEqual(notification.actor, self.bob)

    def test_unauthorized_acceptance_creates_no_notification(self):
        connection, _ = self._send()

        with self.assertRaises(ValidationError):
            self._accept(connection, user=self.alice)

        self.assertFalse(
            Notification.objects.filter(
                recipient=self.alice,
                notification_type=Notification.Type.CONNECTION_ACCEPTED,
            ).exists()
        )

    def test_request_rollback_creates_no_notification(self):
        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    send_connection_request(
                        self.alice,
                        self.bob,
                    )
                    raise RuntimeError("Rollback test")

        self.assertFalse(
            Connection.objects.exists()
        )
        self.assertFalse(
            Notification.objects.exists()
        )

    def test_acceptance_rollback_creates_no_notification(self):
        connection, _ = self._send()

        with self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    accept_connection_request(
                        connection,
                        self.bob,
                    )
                    raise RuntimeError("Rollback test")

        connection.refresh_from_db()

        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

        self.assertFalse(
            Notification.objects.filter(
                notification_type=Notification.Type.CONNECTION_ACCEPTED,
            ).exists()
        )
