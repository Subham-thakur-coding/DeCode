
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Notification
from .services import create_notification


User = get_user_model()


class NotificationCenterViewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="notification-view-alice@example.com",
            password="TestPassword123!",
        )
        cls.bob = User.objects.create_user(
            email="notification-view-bob@example.com",
            password="TestPassword123!",
        )

    def setUp(self):
        self.client.force_login(self.alice)

    def create_item(self, recipient=None, title="Test notification"):
        notification, _ = create_notification(
            recipient=recipient or self.alice,
            notification_type=Notification.Type.SYSTEM,
            title=title,
            message="Notification test message.",
            target_url="/projects/",
        )
        return notification

    def test_center_requires_login(self):
        self.client.logout()

        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertEqual(response.status_code, 302)

    def test_center_renders(self):
        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "notifications/center.html",
        )

    def test_center_only_displays_own_notifications(self):
        self.create_item(title="Alice private notification")
        self.create_item(
            recipient=self.bob,
            title="Bob private notification",
        )

        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertContains(
            response,
            "Alice private notification",
        )
        self.assertNotContains(
            response,
            "Bob private notification",
        )

    def test_unread_filter(self):
        unread = self.create_item(title="Unread notification")
        read = self.create_item(title="Read notification")
        read.mark_as_read()

        response = self.client.get(
            reverse("notifications:center") + "?filter=unread"
        )

        self.assertContains(response, unread.title)
        self.assertNotContains(response, read.title)

    def test_invalid_filter_defaults_to_all(self):
        self.create_item(title="Visible notification")

        response = self.client.get(
            reverse("notifications:center") + "?filter=invalid"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["selected_filter"],
            "all",
        )

    def test_pagination(self):
        for index in range(25):
            self.create_item(title=f"Notification {index}")

        response = self.client.get(
            reverse("notifications:center")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["notifications"]),
            20,
        )
        self.assertTrue(
            response.context["page_obj"].has_next()
        )

    def test_mark_read_requires_post(self):
        notification = self.create_item()

        response = self.client.get(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertEqual(response.status_code, 405)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_mark_read_updates_own_notification(self):
        notification = self.create_item()

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertRedirects(
            response,
            reverse("notifications:center"),
        )

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertIsNotNone(notification.read_at)

    def test_cannot_mark_other_users_notification_read(self):
        notification = self.create_item(recipient=self.bob)

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_mark_all_requires_post(self):
        self.create_item()

        response = self.client.get(
            reverse("notifications:mark_all_read")
        )

        self.assertEqual(response.status_code, 405)
        self.assertEqual(
            Notification.objects.filter(is_read=False).count(),
            1,
        )

    def test_mark_all_only_updates_own_notifications(self):
        alice_notification = self.create_item()
        bob_notification = self.create_item(recipient=self.bob)

        response = self.client.post(
            reverse("notifications:mark_all_read")
        )

        self.assertRedirects(
            response,
            reverse("notifications:center"),
        )

        alice_notification.refresh_from_db()
        bob_notification.refresh_from_db()

        self.assertTrue(alice_notification.is_read)
        self.assertFalse(bob_notification.is_read)

    def test_anonymous_cannot_mark_notification_read(self):
        notification = self.create_item()
        self.client.logout()

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[notification.pk],
            )
        )

        self.assertEqual(response.status_code, 302)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_anonymous_cannot_mark_all_read(self):
        notification = self.create_item()
        self.client.logout()

        response = self.client.post(
            reverse("notifications:mark_all_read")
        )

        self.assertEqual(response.status_code, 302)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_read_action_is_idempotent(self):
        notification = self.create_item()
        url = reverse(
            "notifications:mark_read",
            args=[notification.pk],
        )

        self.client.post(url)
        notification.refresh_from_db()
        original_read_at = notification.read_at

        response = self.client.post(url)

        self.assertEqual(response.status_code, 302)

        notification.refresh_from_db()
        self.assertEqual(
            notification.read_at,
            original_read_at,
        )

    def test_page_two(self):
        for index in range(25):
            self.create_item(title=f"Notification {index}")

        response = self.client.get(
            reverse("notifications:center") + "?page=2"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["notifications"]),
            5,
        )
