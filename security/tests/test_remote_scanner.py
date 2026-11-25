"""Production remote scanner configuration and transport tests."""

import hashlib
import json
import os

from io import BytesIO
from unittest.mock import MagicMock, patch

import requests

from django.test import SimpleTestCase, override_settings

from security.backends.base import ScannerLimits
from security.backends.remote import RemoteScannerBackend
from security.configuration import ScannerConfiguration
from security.exceptions import (
    ScannerConfigurationError,
    ScannerProtocolError,
    ScannerUnavailableError,
    ScannerTimeoutError,
    UploadLimitExceededError,
    UploadInspectionError,
)
from security.factory import create_scanning_service
from security.results import ScanStatus
from security.services import UploadScanningService


TEST_URL = "https://scanner.example.com"
TEST_TOKEN = "T" * 64

PRODUCTION_ENVIRONMENT = {
    "UPLOAD_SECURITY_MODE": "production",
    "UPLOAD_SECURITY_PROVIDER": "remote-clamav",
    "UPLOAD_SECURITY_REMOTE_URL": TEST_URL,
    "UPLOAD_SECURITY_REMOTE_TOKEN": TEST_TOKEN,
}


class RemoteConfigurationTests(SimpleTestCase):

    def test_valid_production_configuration(self):
        configuration = ScannerConfiguration.from_environment(
            PRODUCTION_ENVIRONMENT
        )

        self.assertEqual(configuration.mode, "production")
        self.assertEqual(configuration.provider, "remote-clamav")
        self.assertEqual(configuration.endpoint, TEST_URL)

    def test_token_hidden_from_repr(self):
        configuration = ScannerConfiguration.from_environment(
            PRODUCTION_ENVIRONMENT
        )

        self.assertNotIn(TEST_TOKEN, repr(configuration))

    def test_missing_production_fields(self):
        for key in PRODUCTION_ENVIRONMENT:
            with self.subTest(key=key):
                environment = PRODUCTION_ENVIRONMENT.copy()
                environment.pop(key)

                with self.assertRaises(ScannerConfigurationError):
                    ScannerConfiguration.from_environment(
                        environment
                    )

    def test_insecure_endpoints_rejected(self):
        for endpoint in (
            "http://scanner.example.com",
            "https://user:password@scanner.example.com",
            "https://scanner.example.com/path",
            "https://scanner.example.com?key=value",
            "https://scanner.example.com#fragment",
            "https://scanner.example.com:3310",
            "",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ScannerConfigurationError):
                    ScannerConfiguration.from_environment({
                        **PRODUCTION_ENVIRONMENT,
                        "UPLOAD_SECURITY_REMOTE_URL": endpoint,
                    })

    def test_invalid_tokens_rejected(self):
        for token in (
            "",
            "short",
            "A" * 257,
            "A" * 64 + "\n",
            None,
            True,
        ):
            with self.subTest(token_type=type(token)):
                with self.assertRaises(ScannerConfigurationError):
                    ScannerConfiguration.from_environment({
                        **PRODUCTION_ENVIRONMENT,
                        "UPLOAD_SECURITY_REMOTE_TOKEN": token,
                    })

    def test_development_remote_credentials_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment({
                **PRODUCTION_ENVIRONMENT,
                "UPLOAD_SECURITY_MODE": "development",
                "UPLOAD_SECURITY_PROVIDER": "clamav",
            })

    def test_raw_remote_host_rejected(self):
        with self.assertRaises(ScannerConfigurationError):
            ScannerConfiguration.from_environment({
                **PRODUCTION_ENVIRONMENT,
                "UPLOAD_SECURITY_HOST": "192.0.2.10",
            })

    @override_settings(DEBUG=False)
    def test_production_factory_selects_remote(self):
        with patch.dict(os.environ, {}, clear=True):
            service = create_scanning_service(
                PRODUCTION_ENVIRONMENT
            )

        self.assertIsInstance(
            service.backend,
            RemoteScannerBackend,
        )

    @override_settings(DEBUG=True)
    def test_render_selects_remote(self):
        with patch.dict(
            os.environ,
            {"RENDER": "true"},
            clear=True,
        ):
            service = create_scanning_service(
                PRODUCTION_ENVIRONMENT
            )

        self.assertEqual(
            service.backend.name,
            "remote-clamav",
        )

    @override_settings(DEBUG=True)
    def test_local_debug_cannot_use_production_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ScannerConfigurationError):
                create_scanning_service(
                    PRODUCTION_ENVIRONMENT
                )

    @override_settings(DEBUG=False)
    def test_no_local_fallback(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ScannerConfigurationError):
                create_scanning_service({
                    "UPLOAD_SECURITY_MODE": "development",
                })


class RemoteTransportTests(SimpleTestCase):

    def setUp(self):
        self.backend = RemoteScannerBackend(
            endpoint=TEST_URL,
            token=TEST_TOKEN,
        )

        self.payload = b"Controlled harmless upload."

    def scan_response(self, **overrides):
        def respond(method, path, **kwargs):
            self.assertEqual(method, "POST")
            self.assertEqual(path, "/v1/scan")

            payload = kwargs["payload"]
            headers = kwargs["extra_headers"]

            return {
                "protocol_version": 1,
                "request_id": headers["X-Request-ID"],
                "status": "CLEAN",
                "reason_code": "SCAN_CLEAN",
                "signature": "",
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size_bytes": len(payload),
                **overrides,
            }

        return respond

    def test_clean_scan(self):
        stream = BytesIO(self.payload)

        with patch.object(
            self.backend,
            "_request",
            side_effect=self.scan_response(),
        ):
            result = self.backend.scan(stream)

        self.assertEqual(result.status, ScanStatus.CLEAN)
        self.assertEqual(stream.tell(), len(self.payload))
        self.assertFalse(stream.closed)

    def test_infected_scan(self):
        with patch.object(
            self.backend,
            "_request",
            side_effect=self.scan_response(
                status="INFECTED",
                reason_code="MALWARE_DETECTED",
                signature="Controlled.Test",
            ),
        ):
            result = self.backend.scan(
                BytesIO(self.payload)
            )

        self.assertEqual(result.status, ScanStatus.INFECTED)

    def test_suspicious_scan(self):
        with patch.object(
            self.backend,
            "_request",
            side_effect=self.scan_response(
                status="SUSPICIOUS",
                reason_code="SUSPICIOUS_CONTENT",
                signature="Heuristics.Test",
            ),
        ):
            result = self.backend.scan(
                BytesIO(self.payload)
            )

        self.assertTrue(result.is_blocked)

    def test_error_scan(self):
        with patch.object(
            self.backend,
            "_request",
            side_effect=self.scan_response(
                status="ERROR",
                reason_code="SCANNER_REPORTED_ERROR",
            ),
        ):
            result = self.backend.scan(
                BytesIO(self.payload)
            )

        self.assertTrue(result.is_blocked)

    def test_invalid_verdicts_rejected(self):
        for overrides in (
            {"sha256": "0" * 64},
            {"size_bytes": 1},
            {"size_bytes": True},
            {"request_id": "wrong"},
            {"protocol_version": 2},
            {"protocol_version": True},
            {"status": "UNKNOWN"},
            {"reason_code": "WRONG_REASON"},
            {"signature": "Unexpected"},
            {"unexpected": "field"},
            {
                "status": "INFECTED",
                "reason_code": "MALWARE_DETECTED",
            },
        ):
            with self.subTest(overrides=overrides):
                with patch.object(
                    self.backend,
                    "_request",
                    side_effect=self.scan_response(
                        **overrides
                    ),
                ):
                    with self.assertRaises(ScannerProtocolError):
                        self.backend.scan(
                            BytesIO(self.payload)
                        )

    def test_empty_upload_rejected(self):
        with patch.object(self.backend, "_request") as request:
            with self.assertRaises(UploadInspectionError):
                self.backend.scan(BytesIO())

            request.assert_not_called()

    def test_oversized_upload_rejected(self):
        backend = RemoteScannerBackend(
            endpoint=TEST_URL,
            token=TEST_TOKEN,
            limits=ScannerLimits(max_file_bytes=4),
        )

        with patch.object(backend, "_request") as request:
            with self.assertRaises(UploadLimitExceededError):
                backend.scan(BytesIO(b"12345"))

            request.assert_not_called()

    def test_unavailable_scanner_fails_closed(self):
        service = UploadScanningService(self.backend)

        with patch.object(
            self.backend,
            "_request",
            side_effect=ScannerUnavailableError(),
        ):
            result = service.scan(BytesIO(self.payload))

        self.assertEqual(result.status, ScanStatus.ERROR)
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)

    def test_timeout_fails_closed(self):
        service = UploadScanningService(self.backend)

        with patch.object(
            self.backend,
            "_request",
            side_effect=ScannerTimeoutError(),
        ):
            result = service.scan(BytesIO(self.payload))

        self.assertEqual(result.reason_code, "SCANNER_TIMEOUT")
        self.assertTrue(result.is_blocked)

    def test_recovery_after_unavailability(self):
        service = UploadScanningService(self.backend)

        with patch.object(
            self.backend,
            "_request",
            side_effect=ScannerUnavailableError(),
        ):
            self.assertTrue(
                service.scan(BytesIO(self.payload)).is_blocked
            )

        with patch.object(
            self.backend,
            "_request",
            side_effect=self.scan_response(),
        ):
            self.assertTrue(
                service.scan(BytesIO(self.payload)).is_clean
            )

    def test_healthcheck(self):
        def respond(method, path, **kwargs):
            return {
                "protocol_version": 1,
                "request_id": kwargs["extra_headers"][
                    "X-Request-ID"
                ],
                "available": True,
                "reason_code": "SCANNER_READY",
                "version": "ClamAV controlled-test",
            }

        with patch.object(
            self.backend,
            "_request",
            side_effect=respond,
        ):
            self.assertTrue(
                self.backend.healthcheck().available
            )

    def test_unavailable_healthcheck(self):
        with patch.object(
            self.backend,
            "_request",
            side_effect=ScannerUnavailableError(),
        ):
            self.assertFalse(
                self.backend.healthcheck().available
            )

    def mock_http(self, session_class, body, status=200):
        session = session_class.return_value.__enter__.return_value

        response = MagicMock()
        response.status_code = status
        response.headers = {
            "Content-Type": "application/json",
        }
        response.iter_content.return_value = [body]

        session.request.return_value.__enter__.return_value = (
            response
        )

        return session, response

    @patch("security.backends.remote.requests.Session")
    def test_https_transport_security(self, session_class):
        session, response = self.mock_http(
            session_class,
            json.dumps({"test": True}).encode(),
        )

        import time

        result = self.backend._request(
            "GET",
            "/v1/health",
            deadline=time.monotonic() + 10,
        )

        self.assertEqual(result, {"test": True})

        arguments = session.request.call_args.kwargs

        self.assertTrue(arguments["verify"])
        self.assertFalse(arguments["allow_redirects"])
        self.assertTrue(arguments["stream"])
        self.assertFalse(session.trust_env)

        self.assertEqual(
            arguments["headers"]["Authorization"],
            f"Bearer {TEST_TOKEN}",
        )

    @patch("security.backends.remote.requests.Session")
    def test_redirect_rejected(self, session_class):
        self.mock_http(
            session_class,
            b"{}",
            status=302,
        )

        import time

        with self.assertRaises(ScannerUnavailableError):
            self.backend._request(
                "GET",
                "/v1/health",
                deadline=time.monotonic() + 10,
            )

    @patch("security.backends.remote.requests.Session")
    def test_duplicate_json_fields_rejected(self, session_class):
        self.mock_http(
            session_class,
            b'{"status":"CLEAN","status":"ERROR"}',
        )

        import time

        with self.assertRaises(ScannerProtocolError):
            self.backend._request(
                "GET",
                "/v1/health",
                deadline=time.monotonic() + 10,
            )

    @patch("security.backends.remote.requests.Session")
    def test_oversized_response_rejected(self, session_class):
        self.mock_http(
            session_class,
            b"A" * 8193,
        )

        import time

        with self.assertRaises(ScannerProtocolError):
            self.backend._request(
                "GET",
                "/v1/health",
                deadline=time.monotonic() + 10,
            )

    @patch("security.backends.remote.requests.Session")
    def test_tls_failure_blocks_request(self, session_class):
        session = session_class.return_value.__enter__.return_value

        session.request.side_effect = requests.exceptions.SSLError(
            "Controlled certificate failure."
        )

        import time

        with self.assertRaises(ScannerUnavailableError):
            self.backend._request(
                "GET",
                "/v1/health",
                deadline=time.monotonic() + 10,
            )


    @patch("security.backends.remote.requests.Session")
    def test_http_429_upload_fails_closed(self, session_class):
        session, response = self.mock_http(
            session_class,
            b'{"error":"RATE_LIMIT_EXCEEDED"}',
            status=429,
        )

        service = UploadScanningService(self.backend)
        result = service.scan(BytesIO(self.payload))

        self.assertEqual(result.status, ScanStatus.ERROR)
        self.assertEqual(
            result.reason_code,
            "SCANNER_UNAVAILABLE",
        )
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.requires_incident)

        session.request.assert_called_once()
        response.iter_content.assert_not_called()

    @patch("security.backends.remote.requests.Session")
    def test_http_429_health_fails_closed(self, session_class):
        self.mock_http(
            session_class,
            b'{"error":"RATE_LIMIT_EXCEEDED"}',
            status=429,
        )

        result = self.backend.healthcheck()

        self.assertFalse(result.available)
        self.assertEqual(
            result.reason_code,
            "SCANNER_UNAVAILABLE",
        )
