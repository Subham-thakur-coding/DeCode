"""Tests for DeCode application health evaluation."""

import unittest
from unittest.mock import MagicMock, patch

from django.core.checks import Error, Warning

from netvibe_control_integration.checks import (
    ApplicationHealth,
    evaluate_application_health,
)


class ApplicationHealthTests(unittest.TestCase):

    def database_mock(self, value=1):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (value,)
        return connection

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_healthy_application(self, checks, connections):
        checks.return_value = []
        connections.__getitem__.return_value = self.database_mock()

        result = evaluate_application_health()

        self.assertEqual(result.status, "HEALTHY")
        self.assertIsInstance(result, ApplicationHealth)

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_django_warning_is_not_failure(self, checks, connections):
        checks.return_value = [
            Warning("Example warning", id="test.W001")
        ]
        connections.__getitem__.return_value = self.database_mock()

        result = evaluate_application_health()

        self.assertEqual(result.status, "HEALTHY")

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_django_error_is_degraded(self, checks, connections):
        checks.return_value = [
            Error("Example error", id="test.E001")
        ]
        connections.__getitem__.return_value = self.database_mock()

        result = evaluate_application_health()

        self.assertEqual(result.status, "DEGRADED")

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_database_exception_is_down(self, checks, connections):
        checks.return_value = []
        connections.__getitem__.side_effect = RuntimeError(
            "private-database-connection-string"
        )

        result = evaluate_application_health()

        self.assertEqual(result.status, "DOWN")
        self.assertNotIn(
            "private-database-connection-string",
            result.message,
        )

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_unexpected_database_result_is_down(
        self, checks, connections
    ):
        checks.return_value = []
        connections.__getitem__.return_value = self.database_mock(0)

        result = evaluate_application_health()

        self.assertEqual(result.status, "DOWN")

    @patch("netvibe_control_integration.checks.connections")
    @patch("netvibe_control_integration.checks.run_checks")
    def test_system_check_exception_is_degraded(
        self, checks, connections
    ):
        checks.side_effect = RuntimeError("private-settings-value")
        connections.__getitem__.return_value = self.database_mock()

        result = evaluate_application_health()

        self.assertEqual(result.status, "DEGRADED")
        self.assertNotIn(
            "private-settings-value",
            result.message,
        )


if __name__ == "__main__":
    unittest.main()
