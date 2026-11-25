import os
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from security.configuration import ScannerConfiguration
from security.enforcement import (
    UploadRejectedError,
    enforce_upload,
)
from security.exceptions import ScannerConfigurationError
from security.factory import (
    create_scanner_backend,
    create_scanning_service,
)
from security.results import ScanStatus
from security.runtime_policy import (
    PRODUCTION_ENVIRONMENT_MARKERS,
)


DEVELOPMENT_ENVIRONMENT = {
    "UPLOAD_SECURITY_MODE": "development",
}


class ProductionScannerEnforcementTests(SimpleTestCase):

    def upload(self):
        upload = SimpleUploadedFile(
            "controlled.txt",
            b"Harmless controlled security test.",
            content_type="text/plain",
        )

        self.addCleanup(upload.close)

        return upload

    def assert_configuration_rejection(self, environment):
        with patch(
            "security.factory.ClamAVBackend"
        ) as backend:
            with self.assertRaises(
                UploadRejectedError
            ) as raised:
                enforce_upload(
                    self.upload(),
                    environment=environment,
                )

            backend.assert_not_called()

        result = raised.exception.result

        self.assertEqual(result.status, ScanStatus.ERROR)

        self.assertEqual(
            result.reason_code,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.assertFalse(result.is_clean)
        self.assertTrue(result.is_blocked)
        self.assertTrue(result.is_operational_error)
        self.assertFalse(result.requires_incident)
        self.assertFalse(raised.exception.requires_incident)

    @override_settings(DEBUG=False)
    def test_production_backend_construction_blocked(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "security.factory.ClamAVBackend"
            ) as backend:
                with self.assertRaises(
                    ScannerConfigurationError
                ):
                    create_scanner_backend(
                        ScannerConfiguration()
                    )

                backend.assert_not_called()

    @override_settings(DEBUG=False)
    def test_production_service_construction_blocked(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(
                ScannerConfigurationError
            ):
                create_scanning_service(
                    DEVELOPMENT_ENVIRONMENT
                )

    @override_settings(DEBUG=False)
    def test_production_upload_rejected_without_incident(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection(
                DEVELOPMENT_ENVIRONMENT
            )

    @override_settings(DEBUG=True)
    def test_render_blocks_development_configuration(self):
        for marker in PRODUCTION_ENVIRONMENT_MARKERS:
            with self.subTest(marker=marker):
                with patch.dict(
                    os.environ,
                    {marker: "controlled-test"},
                    clear=True,
                ):
                    self.assert_configuration_rejection(
                        DEVELOPMENT_ENVIRONMENT
                    )

    @override_settings(DEBUG=True)
    def test_render_cannot_be_overridden_by_supplied_mapping(self):
        with patch.dict(
            os.environ,
            {"RENDER": "true"},
            clear=True,
        ):
            self.assert_configuration_rejection({
                "UPLOAD_SECURITY_MODE": "development",
                "RENDER": "false",
            })

    @override_settings(DEBUG=False)
    def test_unconfigured_production_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection({})

    @override_settings(DEBUG=False)
    def test_unsupported_production_transport_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection({
                "UPLOAD_SECURITY_MODE": "production",
            })

    @override_settings(DEBUG=True)
    def test_missing_development_configuration_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection({})

    @override_settings(DEBUG=True)
    def test_remote_raw_clamav_connection_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection({
                "UPLOAD_SECURITY_MODE": "development",
                "UPLOAD_SECURITY_HOST": "192.0.2.10",
            })

    @override_settings(DEBUG=True)
    def test_explicit_local_development_still_supported(self):
        with patch.dict(os.environ, {}, clear=True):
            service = create_scanning_service(
                DEVELOPMENT_ENVIRONMENT
            )

        self.assertEqual(
            service.backend.name,
            "clamav",
        )

    @override_settings(DEBUG=False)
    def test_rejected_upload_remains_unmodified(self):
        upload = self.upload()
        upload.seek(5)

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(UploadRejectedError):
                enforce_upload(
                    upload,
                    environment=DEVELOPMENT_ENVIRONMENT,
                )

        self.assertEqual(upload.tell(), 5)
        self.assertFalse(upload.closed)

    @override_settings(DEBUG=True)
    def test_unsupported_provider_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assert_configuration_rejection({
                "UPLOAD_SECURITY_MODE": "development",
                "UPLOAD_SECURITY_PROVIDER": "unsupported",
            })
