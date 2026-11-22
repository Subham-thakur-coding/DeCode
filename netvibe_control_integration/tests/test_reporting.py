"""Offline tests for explicit performance metric reporting."""

import unittest
from unittest.mock import Mock, patch

from netvibe_control_integration.collectors import (
    PerformanceMeasurement,
)
from netvibe_control_integration.reporting import (
    report_measurement,
)


class MeasurementReportingTests(unittest.TestCase):
    def setUp(self):
        self.measurement = PerformanceMeasurement(
            name="decode.http.response_ms",
            value=25.5,
            unit="ms",
        )

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_disabled_by_default(self, report):
        result = report_measurement(
            self.measurement,
            environ={},
        )

        self.assertFalse(result.attempted)
        self.assertFalse(result.success)
        report.assert_not_called()

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_explicit_false_disables_reporting(self, report):
        result = report_measurement(
            self.measurement,
            environ={
                "NETVIBE_CONTROL_ENABLED": "false",
            },
        )

        self.assertFalse(result.attempted)
        report.assert_not_called()

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_enabled_success(self, report):
        report.return_value = Mock(
            sent=True,
            success=True,
            error=None,
        )

        environ = {
            "NETVIBE_CONTROL_ENABLED": "true",
        }

        result = report_measurement(
            self.measurement,
            environ=environ,
        )

        self.assertTrue(result.attempted)
        self.assertTrue(result.success)

        report.assert_called_once_with(
            name="decode.http.response_ms",
            value=25.5,
            unit="ms",
            environ=environ,
            client=None,
        )

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_enabled_transport_failure(self, report):
        report.return_value = Mock(
            sent=True,
            success=False,
            error="Control metric transport failed.",
        )

        result = report_measurement(
            self.measurement,
            environ={
                "NETVIBE_CONTROL_ENABLED": "true",
            },
        )

        self.assertTrue(result.attempted)
        self.assertFalse(result.success)

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_invalid_measurement_is_rejected(self, report):
        result = report_measurement(
            object(),
            environ={
                "NETVIBE_CONTROL_ENABLED": "true",
            },
        )

        self.assertFalse(result.attempted)
        self.assertFalse(result.success)
        report.assert_not_called()

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_invalid_payload_is_rejected(self, report):
        measurement = PerformanceMeasurement(
            name="INVALID METRIC",
            value=25.5,
        )

        result = report_measurement(
            measurement,
            environ={
                "NETVIBE_CONTROL_ENABLED": "true",
            },
        )

        self.assertFalse(result.attempted)
        self.assertFalse(result.success)
        report.assert_not_called()

    @patch(
        "netvibe_control_integration.reporting.report_metric"
    )
    def test_exception_is_sanitized(self, report):
        report.side_effect = RuntimeError(
            "SECRET_TOKEN_MUST_NOT_LEAK"
        )

        result = report_measurement(
            self.measurement,
            environ={
                "NETVIBE_CONTROL_ENABLED": "true",
            },
        )

        self.assertFalse(result.success)
        self.assertNotIn(
            "SECRET_TOKEN_MUST_NOT_LEAK",
            result.error or "",
        )
