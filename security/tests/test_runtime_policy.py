import os
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from security.configuration import ScannerConfiguration
from security.exceptions import ScannerConfigurationError
from security.runtime_policy import (
    PRODUCTION_ENVIRONMENT_MARKERS,
    enforce_runtime_scanner_policy,
    requires_production_scanner,
)


class RuntimeScannerPolicyTests(SimpleTestCase):

    @override_settings(DEBUG=True)
    def test_local_development_allowed(self):
        configuration = ScannerConfiguration()

        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(requires_production_scanner())

            self.assertIs(
                enforce_runtime_scanner_policy(configuration),
                configuration,
            )

    @override_settings(DEBUG=False)
    def test_non_debug_requires_production(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(requires_production_scanner())

    @override_settings(DEBUG=False)
    def test_non_debug_rejects_development_scanner(self):
        configuration = ScannerConfiguration()

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ScannerConfigurationError):
                enforce_runtime_scanner_policy(configuration)

    @override_settings(DEBUG=True)
    def test_all_render_markers_require_production(self):
        for marker in PRODUCTION_ENVIRONMENT_MARKERS:
            with self.subTest(marker=marker):
                with patch.dict(
                    os.environ,
                    {marker: "controlled-test"},
                    clear=True,
                ):
                    self.assertTrue(
                        requires_production_scanner()
                    )

    @override_settings(DEBUG=True)
    def test_all_render_markers_block_local_scanner(self):
        configuration = ScannerConfiguration()

        for marker in PRODUCTION_ENVIRONMENT_MARKERS:
            with self.subTest(marker=marker):
                with patch.dict(
                    os.environ,
                    {marker: "controlled-test"},
                    clear=True,
                ):
                    with self.assertRaises(
                        ScannerConfigurationError
                    ):
                        enforce_runtime_scanner_policy(
                            configuration
                        )

    @override_settings(DEBUG=True)
    def test_empty_render_marker_still_requires_production(self):
        with patch.dict(
            os.environ,
            {"RENDER": ""},
            clear=True,
        ):
            self.assertTrue(requires_production_scanner())

    @override_settings(DEBUG=True)
    def test_false_render_marker_cannot_disable_policy(self):
        with patch.dict(
            os.environ,
            {"RENDER": "false"},
            clear=True,
        ):
            self.assertTrue(requires_production_scanner())

    @override_settings(DEBUG=True)
    def test_environment_mode_cannot_override_render(self):
        configuration = ScannerConfiguration()

        with patch.dict(
            os.environ,
            {
                "RENDER": "true",
                "UPLOAD_SECURITY_MODE": "development",
            },
            clear=True,
        ):
            with self.assertRaises(ScannerConfigurationError):
                enforce_runtime_scanner_policy(configuration)

    @override_settings(DEBUG=False)
    def test_environment_debug_cannot_override_django(self):
        configuration = ScannerConfiguration()

        with patch.dict(
            os.environ,
            {"DEBUG": "True"},
            clear=True,
        ):
            with self.assertRaises(ScannerConfigurationError):
                enforce_runtime_scanner_policy(configuration)

    def test_invalid_configuration_objects_rejected(self):
        for configuration in (
            None,
            {},
            "development",
            True,
        ):
            with self.subTest(configuration=configuration):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    enforce_runtime_scanner_policy(configuration)

    @override_settings(DEBUG=True)
    def test_unrelated_environment_variables_preserved(self):
        configuration = ScannerConfiguration()

        with patch.dict(
            os.environ,
            {"UNRELATED_SETTING": "controlled-test"},
            clear=True,
        ):
            enforce_runtime_scanner_policy(configuration)

            self.assertEqual(
                os.environ["UNRELATED_SETTING"],
                "controlled-test",
            )

    @override_settings(DEBUG=True)
    def test_missing_scanner_mode_remains_invalid(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment({})

    @override_settings(DEBUG=False)
    def test_unimplemented_production_transport_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment({
                "UPLOAD_SECURITY_MODE": "production",
            })

    @override_settings(DEBUG=True)
    def test_policy_does_not_modify_scanner_configuration(self):
        configuration = ScannerConfiguration(port=3311)

        with patch.dict(os.environ, {}, clear=True):
            result = enforce_runtime_scanner_policy(
                configuration
            )

        self.assertIs(result, configuration)
        self.assertEqual(result.port, 3311)
        self.assertEqual(result.host, "127.0.0.1")
        self.assertEqual(result.mode, "development")
