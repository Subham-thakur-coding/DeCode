
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from .context_processors import notification_context
from .models import Notification
from .services import create_notification


User = get_user_model()


class NotificationContextProcessorTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="context-alice@example.com",
            password="TestPassword123!",
        )

        cls.bob = User.objects.create_user(
            email="context-bob@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.factory = RequestFactory()

    def make_request(self, user):
        request = self.factory.get("/")
        request.user = user
        return request

    def create_item(self, recipient):
        notification, _ = create_notification(
            recipient=recipient,
            notification_type=Notification.Type.SYSTEM,
            title="Test notification",
        )
        return notification

    def test_zero_notifications(self):
        request = self.make_request(self.alice)

        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            0,
        )

    def test_unread_count(self):
        self.create_item(self.alice)
        self.create_item(self.alice)

        request = self.make_request(self.alice)
        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            2,
        )

    def test_read_notifications_are_excluded(self):
        notification = self.create_item(self.alice)
        notification.mark_as_read()

        request = self.make_request(self.alice)
        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            0,
        )

    def test_other_users_notifications_are_excluded(self):
        self.create_item(self.alice)
        self.create_item(self.bob)

        request = self.make_request(self.alice)
        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            1,
        )

    def test_anonymous_user_receives_zero(self):
        from django.contrib.auth.models import AnonymousUser

        request = self.make_request(AnonymousUser())
        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            0,
        )

    def test_inactive_user_receives_zero(self):
        self.alice.is_active = False
        self.alice.save(update_fields=["is_active"])

        request = self.make_request(self.alice)
        result = notification_context(request)

        self.assertEqual(
            result["navbar_unread_notifications"],
            0,
        )
