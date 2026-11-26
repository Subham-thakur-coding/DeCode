import json

from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from chat.floating_views import floating_conversations


class FloatingConversationTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.user = SimpleNamespace(
            pk=1,
            is_authenticated=True,
            is_active=True,
        )

        self.url = reverse(
            "chat:floating_conversations"
        )

    def request(self, user=None, method="GET"):
        request = self.factory.generic(
            method,
            self.url,
        )

        request.user = (
            self.user if user is None else user
        )

        return request

    def item(self, pk=10):
        return {
            "conversation": SimpleNamespace(pk=pk),
            "other_user": SimpleNamespace(
                full_name="Test Developer",
                email="developer@example.invalid",
            ),
        }

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_authorized_conversations(self, query):
        query.return_value = [self.item()]

        response = floating_conversations(
            self.request()
        )

        self.assertEqual(response.status_code, 200)

        payload = json.loads(response.content)

        self.assertTrue(payload["success"])

        self.assertEqual(
            payload["conversations"],
            [{
                "id": 10,
                "name": "Test Developer",
                "url": reverse(
                    "chat:direct",
                    kwargs={"conversation_id": 10},
                ),
            }],
        )

        query.assert_called_once_with(self.user)

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_empty_conversation_list(self, query):
        query.return_value = []

        response = floating_conversations(
            self.request()
        )

        payload = json.loads(response.content)

        self.assertEqual(
            payload["conversations"],
            [],
        )

        self.assertFalse(payload["has_more"])

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_response_limit(self, query):
        query.return_value = [
            self.item(pk)
            for pk in range(1, 61)
        ]

        response = floating_conversations(
            self.request()
        )

        payload = json.loads(response.content)

        self.assertEqual(
            len(payload["conversations"]),
            50,
        )

        self.assertTrue(payload["has_more"])

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_anonymous_access_denied(self, query):
        user = SimpleNamespace(
            is_authenticated=False,
            is_active=False,
        )

        response = floating_conversations(
            self.request(user=user)
        )

        self.assertEqual(response.status_code, 401)

        query.assert_not_called()

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_inactive_access_denied(self, query):
        user = SimpleNamespace(
            is_authenticated=True,
            is_active=False,
        )

        response = floating_conversations(
            self.request(user=user)
        )

        self.assertEqual(response.status_code, 401)

        query.assert_not_called()

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_post_not_allowed(self, query):
        response = floating_conversations(
            self.request(method="POST")
        )

        self.assertEqual(response.status_code, 405)

        query.assert_not_called()

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_private_response_headers(self, query):
        query.return_value = []

        response = floating_conversations(
            self.request()
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

        self.assertIn(
            "private",
            response["Cache-Control"],
        )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

    @patch(
        "chat.floating_views.get_direct_conversation_items"
    )
    def test_query_failure_is_sanitized(self, query):
        query.side_effect = RuntimeError(
            "private internal detail"
        )

        response = floating_conversations(
            self.request()
        )

        self.assertEqual(response.status_code, 500)

        self.assertNotIn(
            b"private internal detail",
            response.content,
        )
