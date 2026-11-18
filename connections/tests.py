
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import Connection
from .services import (
    accept_connection_request,
    are_connected,
    get_connection,
    send_connection_request,
)


User = get_user_model()


class ConnectionTests(TestCase):

    def setUp(self):
        self.alice = User.objects.create_user(
            email="alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )
        self.bob = User.objects.create_user(
            email="bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )
        self.charlie = User.objects.create_user(
            email="charlie@example.com",
            password="TestPassword123!",
            first_name="Charlie",
        )

    def test_send_request(self):
        connection, result = send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertEqual(result, "sent")
        self.assertEqual(
            connection.status,
            Connection.Status.PENDING,
        )

    def test_prevent_self_request(self):
        with self.assertRaises(ValidationError):
            send_connection_request(
                self.alice,
                self.alice,
            )

    def test_prevent_reverse_duplicate(self):
        send_connection_request(self.alice, self.bob)

        with self.assertRaises(ValidationError):
            send_connection_request(self.bob, self.alice)

        self.assertEqual(Connection.objects.count(), 1)

    def test_only_receiver_can_accept(self):
        connection, _ = send_connection_request(
            self.alice,
            self.bob,
        )

        with self.assertRaises(ValidationError):
            accept_connection_request(
                connection,
                self.charlie,
            )

    def test_accept_connection(self):
        connection, _ = send_connection_request(
            self.alice,
            self.bob,
        )

        accept_connection_request(
            connection,
            self.bob,
        )

        self.assertTrue(
            are_connected(self.alice, self.bob)
        )

        self.assertTrue(
            are_connected(self.bob, self.alice)
        )

    def test_pending_users_are_not_connected(self):
        send_connection_request(
            self.alice,
            self.bob,
        )

        self.assertFalse(
            are_connected(self.alice, self.bob)
        )

    def test_pair_lookup_is_direction_independent(self):
        send_connection_request(self.alice, self.bob)

        first = get_connection(self.alice, self.bob)
        second = get_connection(self.bob, self.alice)

        self.assertEqual(first.pk, second.pk)

    def test_anonymous_user_cannot_send_request(self):
        response = self.client.post(
            reverse(
                "connections:send",
                kwargs={
                    "username": self.bob.developer_profile.username,
                },
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_get_request_cannot_modify_connection(self):
        self.client.force_login(self.alice)

        response = self.client.get(
            reverse(
                "connections:send",
                kwargs={
                    "username": self.bob.developer_profile.username,
                },
            )
        )

        self.assertEqual(response.status_code, 405)
        self.assertEqual(Connection.objects.count(), 0)
