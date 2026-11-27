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


from django.test import TestCase as V122TestCase


class V122QueryRegressionTests(V122TestCase):
    def test_websocket_query_scaling_and_attachment_payload(self):
        import inspect
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.utils import timezone
        from connections.models import Connection
        from chat.models import Message, MessageAttachment
        from chat.services import get_or_create_direct_conversation
        from chat.consumers import DirectChatConsumer
        from media_security.models import MediaReservation
        from media_security.validators import validate_upload
        from media_security.quotas import reserve_upload, mark_stored
        User = get_user_model()
        actor = User.objects.create_user(email="query-a@example.invalid", password=None, is_email_verified=True)
        peer = User.objects.create_user(email="query-b@example.invalid", password=None, is_email_verified=True)
        Connection.objects.create(sender=actor, receiver=peer, status=Connection.Status.ACCEPTED)
        conversation, _ = get_or_create_direct_conversation(actor, peer)
        messages = [Message.objects.create(conversation=conversation, sender=actor if i % 2 == 0 else peer, body=f"Query regression {i}") for i in range(50)]
        ids = [m.pk for m in messages]
        media = validate_upload(SimpleUploadedFile("notes.txt", b"Synthetic attachment test"), "CHAT")
        for i, state in enumerate(("STORED", "STORED", "RESERVED", "CLEANUP")):
            reservation = reserve_upload(messages[i].sender, "CHAT", media)
            mark_stored(reservation.pk)
            reservation.refresh_from_db()
            Message.objects.filter(pk=ids[i]).update(has_attachment=True)
            attachment = MessageAttachment.objects.create(message_id=ids[i], reservation=reservation, filename=media.filename, size=media.size, sha256=media.sha256, content_type=media.content_type, is_image=media.is_image)
            if i == 1:
                MessageAttachment.objects.filter(pk=attachment.pk).update(deleted_at=timezone.now())
            MediaReservation.objects.filter(pk=reservation.pk).update(state=state)
        consumer = DirectChatConsumer()
        consumer.user = actor
        consumer.conversation_id = conversation.pk
        refresh = inspect.unwrap(DirectChatConsumer.fetch_message_refresh)
        sync = inspect.unwrap(DirectChatConsumer.fetch_messages_after)
        expected = [consumer.serialize_message(m) for m in Message.objects.filter(pk__in=ids).select_related("sender").order_by("pk")]
        self.assertEqual(len(expected[0]["attachments"]), 1)
        self.assertTrue(all(not expected[i]["attachments"] for i in (1, 2, 3)))
        for size in (1, 10, 50):
            with self.subTest(size=size):
                with self.assertNumQueries(4):
                    result = refresh(consumer, ids[:size])
                self.assertTrue(result["success"])
                self.assertEqual(result["messages"], expected[:size])
                with self.assertNumQueries(4):
                    result = sync(consumer, 0 if size == 50 else ids[49-size])
                self.assertTrue(result["success"])
                self.assertEqual(result["messages"], expected[-size:])

    def test_recovery_inspection_query_budget(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.utils import timezone
        from media_security.models import MediaReservation
        from media_security.recovery import inspect_media_recovery
        from media_security.validators import validate_upload
        from media_security.quotas import reserve_upload, mark_stored
        now = timezone.now()
        with self.assertNumQueries(1):
            empty = inspect_media_recovery()
        self.assertEqual(empty, dict(reserved=0, stored=0, cleanup=0, released=0, stale_reserved=0, eligible_cleanup=0))
        owner = get_user_model().objects.create_user(email="recovery-query@example.invalid", password=None, is_email_verified=True)
        media = validate_upload(SimpleUploadedFile("notes.txt", b"Synthetic attachment test"), "CHAT")
        cutoff = now - timedelta(minutes=15)
        for i, state in enumerate(("STORED", "STORED", "RESERVED", "CLEANUP", "RELEASED", "RESERVED", "CLEANUP")):
            reservation = reserve_upload(owner, "CHAT", media)
            mark_stored(reservation.pk)
            MediaReservation.objects.filter(pk=reservation.pk).update(state=state, updated_at=cutoff if i % 2 == 0 else now)
        with patch("media_security.recovery.timezone.now", return_value=now):
            with self.assertNumQueries(1):
                actual = inspect_media_recovery()
        self.assertEqual(actual, dict(reserved=2, stored=2, cleanup=2, released=1, stale_reserved=1, eligible_cleanup=1))
