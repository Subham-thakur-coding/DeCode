"""Tests for validated scanner configuration and backend selection."""

from dataclasses import FrozenInstanceError
from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase

from security.backends.base import ScannerLimits
from security.backends.clamav import ClamAVBackend
from security.configuration import ScannerConfiguration
from security.exceptions import ScannerConfigurationError
from security.factory import (
    create_scanner_backend,
    create_scanning_service,
)
from security.results import ScanStatus
from security.services import UploadScanningService

from django.test import override_settings as runtime_test_settings


class ScannerConfigurationTests(SimpleTestCase):

    def setUp(self):
        self.environment = {
            "UPLOAD_SECURITY_MODE": "development",
        }

    def load(self, **overrides):
        environment = {
            **self.environment,
            **overrides,
        }

        return ScannerConfiguration.from_environment(
            environment
        )

    def test_default_development_configuration(self):
        configuration = self.load()

        self.assertEqual(configuration.mode, "development")
        self.assertEqual(configuration.provider, "clamav")
        self.assertEqual(configuration.host, "127.0.0.1")
        self.assertEqual(configuration.port, 3310)

    def test_default_resource_limits(self):
        configuration = self.load()

        self.assertEqual(
            configuration.limits,
            ScannerLimits(),
        )

    def test_custom_port(self):
        configuration = self.load(
            UPLOAD_SECURITY_PORT="3311"
        )

        self.assertEqual(configuration.port, 3311)

    def test_custom_resource_limits(self):
        configuration = self.load(
            UPLOAD_SECURITY_MAX_FILE_BYTES="1024",
            UPLOAD_SECURITY_CHUNK_BYTES="128",
            UPLOAD_SECURITY_CONNECT_TIMEOUT="1.5",
            UPLOAD_SECURITY_SCAN_TIMEOUT="10",
        )

        self.assertEqual(
            configuration.limits,
            ScannerLimits(
                max_file_bytes=1024,
                chunk_bytes=128,
                connect_timeout=1.5,
                scan_timeout=10,
            ),
        )

    def test_explicit_mode_required(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment({})

    def test_invalid_modes(self):
        for value in (
            "",
            "disabled",
            "test",
            "bypass",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_MODE=value
                    )

    def test_production_blocked_until_secure_transport(self):
        with self.assertRaises(ScannerConfigurationError):
            self.load(
                UPLOAD_SECURITY_MODE="production"
            )

    def test_invalid_providers(self):
        for value in (
            "",
            "none",
            "disabled",
            "unknown",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_PROVIDER=value
                    )

    def test_remote_connections_rejected(self):
        for value in (
            "0.0.0.0",
            "192.168.1.10",
            "example.com",
            "localhost",
            "::1",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_HOST=value
                    )

    def test_invalid_ports(self):
        for value in (
            "0",
            "-1",
            "65536",
            "abc",
            "1.5",
            "",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_PORT=value
                    )

    def test_invalid_file_limits(self):
        for value in (
            "0",
            "-1",
            "10485761",
            "invalid",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_MAX_FILE_BYTES=value
                    )

    def test_invalid_chunk_limits(self):
        for value in (
            "0",
            "-1",
            "1048577",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_CHUNK_BYTES=value
                    )

    def test_invalid_timeouts(self):
        for value in (
            "0",
            "-1",
            "nan",
            "inf",
            "invalid",
            "121",
        ):
            with self.subTest(value=value):
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    self.load(
                        UPLOAD_SECURITY_SCAN_TIMEOUT=value
                    )

    def test_connection_timeout_exceeds_scan_timeout(self):
        with self.assertRaises(ScannerConfigurationError):
            self.load(
                UPLOAD_SECURITY_CONNECT_TIMEOUT="10",
                UPLOAD_SECURITY_SCAN_TIMEOUT="5",
            )

    def test_nonstring_environment_value_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            self.load(
                UPLOAD_SECURITY_PORT=True
            )

    def test_invalid_environment_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment([])

    def test_configuration_is_immutable(self):
        configuration = self.load()

        with self.assertRaises(FrozenInstanceError):
            configuration.port = 3311

    def test_direct_invalid_configuration_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration(port=True)

    def test_direct_invalid_limits_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration(limits={})

    def test_provider_and_mode_normalization(self):
        configuration = self.load(
            UPLOAD_SECURITY_MODE=" DEVELOPMENT ",
            UPLOAD_SECURITY_PROVIDER=" CLAMAV ",
        )

        self.assertEqual(configuration.mode, "development")
        self.assertEqual(configuration.provider, "clamav")

    def test_process_environment_loading(self):
        with patch.dict(
            "os.environ",
            self.environment,
            clear=True,
        ):
            configuration = (
                ScannerConfiguration.from_environment()
            )

        self.assertEqual(configuration.mode, "development")


@runtime_test_settings(DEBUG=True)
class ScannerFactoryTests(SimpleTestCase):

    def setUp(self):
        self.environment = {
            "UPLOAD_SECURITY_MODE": "development",
        }

    def test_create_clamav_backend(self):
        configuration = ScannerConfiguration()

        backend = create_scanner_backend(configuration)

        self.assertIsInstance(backend, ClamAVBackend)
        self.assertEqual(backend.name, "clamav")

    def test_backend_receives_configured_limits(self):
        limits = ScannerLimits(
            max_file_bytes=1024,
            chunk_bytes=128,
        )

        configuration = ScannerConfiguration(
            limits=limits
        )

        backend = create_scanner_backend(configuration)

        self.assertEqual(backend.limits, limits)

    def test_invalid_configuration_object(self):
        with self.assertRaises(ScannerConfigurationError):
            create_scanner_backend({})

    def test_create_scanning_service(self):
        service = create_scanning_service(
            self.environment
        )

        self.assertIsInstance(
            service,
            UploadScanningService,
        )

        self.assertIsInstance(
            service.backend,
            ClamAVBackend,
        )

    def test_missing_configuration_fails_closed(self):
        with self.assertRaises(ScannerConfigurationError):
            create_scanning_service({})

    def test_invalid_provider_has_no_fallback(self):
        with self.assertRaises(ScannerConfigurationError):
            create_scanning_service({
                **self.environment,
                "UPLOAD_SECURITY_PROVIDER": "disabled",
            })

    def test_production_has_no_local_fallback(self):
        with self.assertRaises(ScannerConfigurationError):
            create_scanning_service({
                "UPLOAD_SECURITY_MODE": "production",
            })

    def test_unavailable_scanner_blocks_upload(self):
        service = create_scanning_service(
            self.environment
        )

        with patch(
            "socket.create_connection",
            side_effect=ConnectionRefusedError(),
        ):
            result = service.scan(
                BytesIO(b"Harmless test content")
            )

        self.assertEqual(result.status, ScanStatus.ERROR)
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)