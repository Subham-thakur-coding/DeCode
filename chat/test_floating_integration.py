from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from chat.models import ConversationMember, Message
from chat.services import get_or_create_direct_conversation
from connections.models import Connection
from community.models import CommunityPost


@override_settings(
    CHANNEL_LAYERS={
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer"
        }
    },
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache"
        }
    },
)
class FloatingChatIntegrationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.alice = User.objects.create_user(
            email="floating-alice@example.invalid",
            password="FloatingTestPassword123!",
            first_name="Alice",
            is_email_verified=True,
        )

        cls.bob = User.objects.create_user(
            email="floating-bob@example.invalid",
            password="FloatingTestPassword123!",
            first_name="Bob",
            is_email_verified=True,
        )

        cls.charlie = User.objects.create_user(
            email="floating-charlie@example.invalid",
            password="FloatingTestPassword123!",
            first_name="Charlie",
            is_email_verified=True,
        )

        cls.connection = Connection.objects.create(
            sender=cls.alice,
            receiver=cls.bob,
            status=Connection.Status.ACCEPTED,
        )

        cls.conversation, _ = (
            get_or_create_direct_conversation(
                cls.alice,
                cls.bob,
            )
        )

        cls.message = Message.objects.create(
            conversation=cls.conversation,
            sender=cls.alice,
            body="Private floating chat test message",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.alice,
            content="Floating chat community integration test",
        )

    def setUp(self):
        self.client.force_login(self.alice)

        self.list_url = reverse(
            "chat:floating_conversations"
        )

        self.panel_url = reverse(
            "chat:floating_panel",
            kwargs={
                "conversation_id": self.conversation.pk,
            },
        )

        self.direct_url = reverse(
            "chat:direct",
            kwargs={
                "conversation_id": self.conversation.pk,
            },
        )

    def assert_private(self, response):
        cache_control = response.get(
            "Cache-Control", ""
        )

        self.assertIn("private", cache_control)
        self.assertIn("no-store", cache_control)

    def assert_denied(self, response):
        self.assertIn(
            response.status_code,
            (401, 403, 404),
        )

        self.assertNotIn(
            self.message.body.encode(),
            response.content,
        )

    def test_participant_can_list_conversation(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])

        items = data["conversations"]

        self.assertEqual(len(items), 1)

        self.assertEqual(
            items[0]["id"],
            self.conversation.pk,
        )

        self.assertIsInstance(items[0]["name"], str)

        self.assertEqual(
            items[0]["url"],
            self.direct_url,
        )

        self.assert_private(response)

    def test_other_participant_can_list_conversation(self):
        self.client.force_login(self.bob)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["conversations"][0]["id"],
            self.conversation.pk,
        )

    def test_participant_can_render_panel(self):
        response = self.client.get(self.panel_url)

        self.assertContains(
            response,
            self.message.body,
        )

        self.assertContains(
            response,
            "decode-floating-panel",
        )

        self.assertContains(
            response,
            "decode-chat-message-hydration",
        )

        self.assert_private(response)

    def test_other_participant_can_render_panel(self):
        self.client.force_login(self.bob)

        response = self.client.get(self.panel_url)

        self.assertContains(
            response,
            self.message.body,
        )

    def test_unconnected_user_cannot_list_private_chat(self):
        self.client.force_login(self.charlie)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["conversations"],
            [],
        )

    def test_unconnected_user_cannot_open_panel(self):
        self.client.force_login(self.charlie)

        self.assert_denied(
            self.client.get(self.panel_url)
        )

    def test_anonymous_cannot_list_conversations(self):
        self.client.logout()

        self.assert_denied(
            self.client.get(self.list_url)
        )

    def test_anonymous_cannot_open_panel(self):
        self.client.logout()

        self.assert_denied(
            self.client.get(self.panel_url)
        )

    def test_revoked_connection_removed_from_list(self):
        self.connection.delete()

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["conversations"],
            [],
        )

    def test_revoked_connection_cannot_open_panel(self):
        self.connection.delete()

        self.assert_denied(
            self.client.get(self.panel_url)
        )

    def test_removed_membership_cannot_open_panel(self):
        ConversationMember.objects.filter(
            conversation=self.conversation,
            user=self.alice,
        ).delete()

        self.assert_denied(
            self.client.get(self.panel_url)
        )

    def test_inactive_recipient_removed_from_list(self):
        User = get_user_model()

        User.objects.filter(
            pk=self.bob.pk
        ).update(is_active=False)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["conversations"],
            [],
        )

    def test_inactive_recipient_panel_denied(self):
        User = get_user_model()

        User.objects.filter(
            pk=self.bob.pk
        ).update(is_active=False)

        self.assert_denied(
            self.client.get(self.panel_url)
        )

    def test_nonexistent_panel_denied(self):
        url = reverse(
            "chat:floating_panel",
            kwargs={
                "conversation_id": 2147483647,
            },
        )

        self.assert_denied(
            self.client.get(url)
        )

    def test_panel_rejects_post(self):
        response = self.client.post(
            self.panel_url
        )

        self.assertEqual(
            response.status_code,
            405,
        )

    def test_full_page_chat_remains_available(self):
        response = self.client.get(self.direct_url)

        self.assertContains(
            response,
            self.message.body,
        )

        self.assertNotContains(
            response,
            'id="decode-floating-chat"',
        )

    def test_authenticated_community_launcher(self):
        response = self.client.get(
            reverse("community:feed")
        )

        self.assertContains(
            response,
            'id="decode-floating-chat"',
            count=1,
        )

    def test_guest_community_launcher_hidden(self):
        self.client.logout()

        response = self.client.get(
            reverse("community:feed")
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertNotContains(
            response,
            'id="decode-floating-chat"',
        )
