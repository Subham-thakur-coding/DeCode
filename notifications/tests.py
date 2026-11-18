
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import Notification
from .services import (
    create_notification,
    get_unread_count,
    get_user_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)


User = get_user_model()


class NotificationServiceTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="notification-alice@example.com",
            password="TestPassword123!",
        )
        cls.bob = User.objects.create_user(
            email="notification-bob@example.com",
            password="TestPassword123!",
        )

    def create_test_notification(self, recipient=None, **kwargs):
        return create_notification(
            recipient=recipient or self.alice,
            notification_type=Notification.Type.SYSTEM,
            title="Test notification",
            **kwargs,
        )

    def test_create_notification(self):
        notification, created = self.create_test_notification()

        self.assertTrue(created)
        self.assertEqual(notification.recipient, self.alice)
        self.assertFalse(notification.is_read)

    def test_duplicate_event_key_is_idempotent(self):
        first, first_created = self.create_test_notification(
            event_key="event-100",
        )
        second, second_created = self.create_test_notification(
            event_key="event-100",
        )

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Notification.objects.count(), 1)

    def test_same_event_key_allowed_for_different_recipients(self):
        self.create_test_notification(
            event_key="event-200",
        )
        self.create_test_notification(
            recipient=self.bob,
            event_key="event-200",
        )

        self.assertEqual(Notification.objects.count(), 2)

    def test_notifications_are_recipient_scoped(self):
        self.create_test_notification()
        self.create_test_notification(recipient=self.bob)

        self.assertEqual(
            get_user_notifications(self.alice).count(),
            1,
        )
        self.assertEqual(
            get_user_notifications(self.bob).count(),
            1,
        )

    def test_unread_count(self):
        self.create_test_notification()
        self.create_test_notification(event_key="another-event")

        self.assertEqual(get_unread_count(self.alice), 2)
        self.assertEqual(get_unread_count(self.bob), 0)

    def test_mark_notification_read(self):
        notification, _ = self.create_test_notification()

        updated = mark_notification_read(
            user=self.alice,
            notification_id=notification.pk,
        )

        self.assertTrue(updated)

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertIsNotNone(notification.read_at)

    def test_other_user_cannot_mark_notification_read(self):
        notification, _ = self.create_test_notification()

        updated = mark_notification_read(
            user=self.bob,
            notification_id=notification.pk,
        )

        self.assertFalse(updated)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_marking_read_twice_is_idempotent(self):
        notification, _ = self.create_test_notification()

        self.assertTrue(
            mark_notification_read(
                user=self.alice,
                notification_id=notification.pk,
            )
        )

        self.assertFalse(
            mark_notification_read(
                user=self.alice,
                notification_id=notification.pk,
            )
        )

    def test_mark_all_read_only_affects_current_user(self):
        self.create_test_notification()
        self.create_test_notification(event_key="second")
        self.create_test_notification(
            recipient=self.bob,
            event_key="third",
        )

        updated = mark_all_notifications_read(
            user=self.alice,
        )

        self.assertEqual(updated, 2)
        self.assertEqual(get_unread_count(self.alice), 0)
        self.assertEqual(get_unread_count(self.bob), 1)

    def test_invalid_notification_type_rejected(self):
        with self.assertRaises(ValidationError):
            create_notification(
                recipient=self.alice,
                notification_type="invalid",
                title="Invalid",
            )

    def test_external_url_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_test_notification(
                target_url="https://example.com",
            )

    def test_protocol_relative_url_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_test_notification(
                target_url="//example.com",
            )

    def test_valid_internal_url_accepted(self):
        notification, _ = self.create_test_notification(
            target_url="/projects/",
        )

        self.assertEqual(
            notification.target_url,
            "/projects/",
        )

    def test_empty_title_rejected(self):
        with self.assertRaises(ValidationError):
            create_notification(
                recipient=self.alice,
                notification_type=Notification.Type.SYSTEM,
                title="   ",
            )

    def test_anonymous_user_cannot_read_notifications(self):
        from django.contrib.auth.models import AnonymousUser

        with self.assertRaises(ValidationError):
            get_user_notifications(AnonymousUser())
