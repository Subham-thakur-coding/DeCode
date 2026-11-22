"""Offline contract tests for DeCode metric reporting."""

import math
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from netvibe_control_integration.metrics import (
    build_metric_payload,
    report_metric,
)


class MetricPayloadTests(unittest.TestCase):
    def test_valid_payload(self):
        payload = build_metric_payload(
            name="decode.database.latency_ms",
            value=12.5,
            unit="ms",
        )
        self.assertEqual(payload["value"], 12.5)
        self.assertEqual(payload["unit"], "ms")
        self.assertEqual(set(payload), {
            "name", "value", "unit", "observed_at"
        })

    def test_invalid_names(self):
        for name in ("", "Bad.Name", "bad..name", "x" * 81):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    build_metric_payload(name=name, value=1)

    def test_invalid_values(self):
        for value in (
            True, None, "1", math.nan,
            math.inf, -math.inf, 1e101,
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    build_metric_payload(name="decode.test", value=value)

    def test_invalid_unit(self):
        with self.assertRaises(ValueError):
            build_metric_payload(
                name="decode.test",
                value=1,
                unit="x" * 33,
            )

    def test_naive_timestamp(self):
        with self.assertRaises(ValueError):
            build_metric_payload(
                name="decode.test",
                value=1,
                observed_at=datetime(2026, 11, 22),
            )

    def test_future_timestamp(self):
        with self.assertRaises(ValueError):
            build_metric_payload(
                name="decode.test",
                value=1,
                observed_at=(
                    datetime.now(timezone.utc)
                    + timedelta(minutes=10)
                ),
            )


class MetricReportingTests(unittest.TestCase):
    def setUp(self):
        self.application_id = str(uuid.uuid4())
        self.env = {
            "NETVIBE_CONTROL_ENABLED": "true",
            "NETVIBE_CONTROL_APPLICATION_ID": self.application_id,
        }

    def test_disabled_never_calls_client(self):
        client = Mock()
        result = report_metric(
            name="decode.test",
            value=1,
            environ={"NETVIBE_CONTROL_ENABLED": "false"},
            client=client,
        )
        self.assertFalse(result.sent)
        client.safe_post.assert_not_called()

    def test_successful_metric(self):
        client = Mock()
        client.safe_post.return_value = SimpleNamespace(
            ok=True,
            status_code=201,
        )
        result = report_metric(
            name="decode.test",
            value=1,
            unit="count",
            environ=self.env,
            client=client,
        )
        self.assertTrue(result.sent)
        self.assertTrue(result.success)
        client.safe_post.assert_called_once()
        path, payload = client.safe_post.call_args.args
        self.assertIn(self.application_id, path)
        self.assertEqual(payload["name"], "decode.test")

    def test_failed_response(self):
        client = Mock()
        client.safe_post.return_value = SimpleNamespace(
            ok=False,
            status_code=401,
        )
        result = report_metric(
            name="decode.test",
            value=1,
            environ=self.env,
            client=client,
        )
        self.assertTrue(result.sent)
        self.assertFalse(result.success)
        self.assertEqual(result.status_code, 401)


    def test_transport_exception_is_sanitized(self):
        client = Mock()
        client.safe_post.side_effect = RuntimeError(
            "SECRET_TRANSPORT_DIAGNOSTIC"
        )

        result = report_metric(
            name="decode.test",
            value=1,
            environ=self.env,
            client=client,
        )

        self.assertTrue(result.sent)
        self.assertFalse(result.success)
        self.assertIsNone(result.status_code)
        self.assertNotIn(
            "SECRET_TRANSPORT_DIAGNOSTIC",
            result.error or "",
        )
        client.safe_post.assert_called_once()

    def test_invalid_application_id(self):
        client = Mock()
        env = dict(self.env)
        env["NETVIBE_CONTROL_APPLICATION_ID"] = "invalid"
        result = report_metric(
            name="decode.test",
            value=1,
            environ=env,
            client=client,
        )
        self.assertFalse(result.sent)
        client.safe_post.assert_not_called()

    def test_invalid_payload_never_calls_client(self):
        client = Mock()
        result = report_metric(
            name="Bad Name",
            value=1,
            environ=self.env,
            client=client,
        )
        self.assertFalse(result.sent)
        client.safe_post.assert_not_called()

    @patch(
        "netvibe_control_integration.metrics.create_control_client"
    )
    def test_client_construction_error_is_safe(self, factory):
        from netvibe_control_integration.config import (
            ControlIntegrationError,
        )
        factory.side_effect = ControlIntegrationError(
            "Private configuration detail"
        )
        result = report_metric(
            name="decode.test",
            value=1,
            environ=self.env,
        )
        self.assertFalse(result.sent)
        self.assertNotIn(
            "Private configuration detail",
            result.error or "",
        )
