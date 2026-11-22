"""Tests for secure NetVibe Control configuration."""

import secrets
import socket
import unittest
import uuid
from unittest.mock import patch

from netvibe_control_integration import (
    ControlIntegrationError,
    create_control_client,
    is_control_enabled,
)


class ControlConfigurationTests(unittest.TestCase):

    def setUp(self):
        self.token = (
            f"nvc_{uuid.uuid4()}."
            f"{secrets.token_urlsafe(32)}"
        )

    def test_disabled_by_default(self):
        self.assertFalse(is_control_enabled({}))
        self.assertIsNone(create_control_client({}))

    def test_disabled_ignores_invalid_credentials(self):
        self.assertIsNone(create_control_client({
            "NETVIBE_CONTROL_ENABLED": "false",
            "NETVIBE_CONTROL_API_TOKEN": "invalid",
        }))

    def test_enabled_value_is_explicit(self):
        self.assertTrue(is_control_enabled({
            "NETVIBE_CONTROL_ENABLED": " TRUE ",
        }))
        self.assertFalse(is_control_enabled({
            "NETVIBE_CONTROL_ENABLED": "1",
        }))

    def test_enabled_requires_configuration(self):
        with self.assertRaises(ControlIntegrationError):
            create_control_client({
                "NETVIBE_CONTROL_ENABLED": "true",
            })

    def test_invalid_token_is_rejected_without_leaking_it(self):
        token = "invalid-private-value"

        with self.assertRaises(ControlIntegrationError) as caught:
            create_control_client({
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_BASE_URL": "https://example.invalid",
                "NETVIBE_CONTROL_API_TOKEN": token,
            })

        self.assertNotIn(token, str(caught.exception))

    def test_http_remote_endpoint_is_rejected(self):
        with self.assertRaises(ControlIntegrationError):
            create_control_client({
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_BASE_URL": "http://example.invalid",
                "NETVIBE_CONTROL_API_TOKEN": self.token,
            })

    def test_valid_client_construction_makes_no_request(self):
        with patch.object(
            socket.socket,
            "connect",
            side_effect=AssertionError("Network connection attempted"),
        ):
            client = create_control_client({
                "NETVIBE_CONTROL_ENABLED": "true",
                "NETVIBE_CONTROL_BASE_URL": "https://example.invalid",
                "NETVIBE_CONTROL_API_TOKEN": self.token,
            })

        self.assertIsNotNone(client)

    def test_environment_override_is_isolated(self):
        with patch.dict(
            "os.environ",
            {"NETVIBE_CONTROL_ENABLED": "true"},
            clear=True,
        ):
            self.assertIsNone(create_control_client({
                "NETVIBE_CONTROL_ENABLED": "false",
            }))


if __name__ == "__main__":
    unittest.main()
