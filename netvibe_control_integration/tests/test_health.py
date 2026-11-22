"""Unit tests for DeCode health reporting."""

import unittest
import uuid
from unittest.mock import Mock, patch

from netvibe_control_integration.health import report_health


class HealthReportingTests(unittest.TestCase):

    def setUp(self):
        self.app_id = str(uuid.uuid4())
        self.env = {
            "NETVIBE_CONTROL_ENABLED": "true",
            "NETVIBE_CONTROL_APPLICATION_ID": self.app_id,
        }
        self.client = Mock()

    def test_disabled_does_not_send(self):
        result = report_health(
            status="HEALTHY",
            environ={},
            client=self.client,
        )
        self.assertFalse(result.sent)
        self.client.safe_post.assert_not_called()

    def test_missing_application_id_does_not_send(self):
        result = report_health(
            status="HEALTHY",
            environ={"NETVIBE_CONTROL_ENABLED": "true"},
            client=self.client,
        )
        self.assertFalse(result.sent)
        self.client.safe_post.assert_not_called()

    def test_invalid_application_id_does_not_send(self):
        env = dict(self.env)
        env["NETVIBE_CONTROL_APPLICATION_ID"] = "invalid"

        result = report_health(
            status="HEALTHY",
            environ=env,
            client=self.client,
        )
        self.assertFalse(result.sent)
        self.client.safe_post.assert_not_called()

    def test_invalid_status_does_not_send(self):
        result = report_health(
            status="UNKNOWN",
            environ=self.env,
            client=self.client,
        )
        self.assertFalse(result.sent)
        self.client.safe_post.assert_not_called()

    def test_oversized_message_does_not_send(self):
        result = report_health(
            status="HEALTHY",
            message="x" * 501,
            environ=self.env,
            client=self.client,
        )
        self.assertFalse(result.sent)
        self.client.safe_post.assert_not_called()

    def test_successful_health_report(self):
        self.client.safe_post.return_value = Mock(
            ok=True,
            status_code=201,
        )

        result = report_health(
            status="HEALTHY",
            message="DeCode operational",
            environ=self.env,
            client=self.client,
        )

        self.assertTrue(result.sent)
        self.assertTrue(result.success)
        self.assertEqual(result.status_code, 201)

        args, _ = self.client.safe_post.call_args
        self.assertEqual(
            args[0],
            f"/api/v1/monitoring/health/{self.app_id}/",
        )
        self.assertEqual(args[1]["status"], "HEALTHY")
        self.assertEqual(
            set(args[1]),
            {"status", "message", "observed_at"},
        )
        self.assertTrue(args[1]["observed_at"].endswith("Z"))

    def test_rejected_health_report(self):
        self.client.safe_post.return_value = Mock(
            ok=False,
            status_code=403,
        )

        result = report_health(
            status="DEGRADED",
            environ=self.env,
            client=self.client,
        )

        self.assertTrue(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(result.status_code, 403)

    def test_transport_exception_is_sanitized(self):
        self.client.safe_post.side_effect = RuntimeError(
            "secret-token-value"
        )

        result = report_health(
            status="DOWN",
            environ=self.env,
            client=self.client,
        )

        self.assertTrue(result.sent)
        self.assertFalse(result.success)
        self.assertNotIn(
            "secret-token-value",
            result.error or "",
        )

    def test_missing_sdk_configuration_is_safe(self):
        result = report_health(
            status="HEALTHY",
            environ=self.env,
        )

        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(
            result.error,
            "Control configuration is invalid.",
        )

    def test_invalid_sdk_token_is_safe(self):
        env = {
            **self.env,
            "NETVIBE_CONTROL_BASE_URL": "https://example.invalid",
            "NETVIBE_CONTROL_API_TOKEN": "private-invalid-token",
        }

        result = report_health(
            status="HEALTHY",
            environ=env,
        )

        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertNotIn(
            "private-invalid-token",
            result.error or "",
        )

    def test_client_factory_error_prevents_request(self):
        with patch(
            "netvibe_control_integration.health.create_control_client",
            side_effect=__import__(
                "netvibe_control_integration.config",
                fromlist=["ControlIntegrationError"],
            ).ControlIntegrationError("private-secret"),
        ) as factory:
            result = report_health(
                status="HEALTHY",
                environ=self.env,
            )

        factory.assert_called_once()
        self.assertFalse(result.sent)
        self.assertFalse(result.success)
        self.assertNotIn("private-secret", result.error or "")


if __name__ == "__main__":
    unittest.main()
