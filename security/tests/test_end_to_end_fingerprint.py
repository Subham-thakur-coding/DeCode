"""End-to-end upload fingerprint and incident integrity tests."""

import hashlib
import json
import unittest

from unittest.mock import patch

from django.urls import reverse

from profiles.test_avatar_http_security import (
    AvatarHTTPSecurityTests as ProfileBase,
)

from profiles.test_admin_avatar_security import (
    AdminAvatarSecurityTests as AdminBase,
)

from profiles.test_avatar_security import make_avatar
from profiles.avatar_security import inspect_avatar_upload

from support.test_screenshot_enforcement import (
    ScreenshotEnforcementTests as SupportBase,
)

from support.test_screenshot_security import make_screenshot
from support.screenshot_security import inspect_screenshot_upload
from support.models import BugReport

from workspace.tests.test_resource_malware_enforcement import (
    WorkspaceMalwareEnforcementTests as WorkspaceBase,
)

from workspace.upload_security import inspect_workspace_upload
from workspace.models import WorkspaceResource

from security.backends.remote import RemoteScannerBackend
from security.services import UploadScanningService
from security.results import ScanStatus

from security.tests.test_http_incident_lifecycle import (
    IncidentAssertions,
)


class FingerprintAssertions(IncidentAssertions):

    def install_integrated_scanner(
        self,
        inspection_mock,
        real_inspector,
        expected,
        *,
        status="CLEAN",
        mismatch=None,
    ):
        """Use real inspection and remote verdict validation."""

        self.expected_content = expected
        self.expected_hash = hashlib.sha256(expected).hexdigest()

        self.received_payloads = []
        self.verified_results = []

        backend = RemoteScannerBackend(
            endpoint="https://scanner.example.invalid",
            token="A" * 64,
        )

        service = UploadScanningService(backend)

        def remote_response(method, path, **kwargs):

            self.assertEqual(method, "POST")
            self.assertEqual(path, "/v1/scan")

            self.storage_save.assert_not_called()

            payload = kwargs["payload"]
            headers = kwargs["extra_headers"]

            self.received_payloads.append(payload)

            self.assertEqual(payload, expected)

            self.assertEqual(
                headers["X-Content-SHA256"],
                self.expected_hash,
            )

            self.assertEqual(
                hashlib.sha256(payload).hexdigest(),
                self.expected_hash,
            )

            self.assertEqual(len(payload), len(expected))

            result = {
                "protocol_version": 1,
                "request_id": headers["X-Request-ID"],
                "status": status,
                "reason_code": (
                    "SCAN_CLEAN"
                    if status == "CLEAN"
                    else "MALWARE_DETECTED"
                ),
                "signature": (
                    ""
                    if status == "CLEAN"
                    else "Controlled.Integrated.Test"
                ),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size_bytes": len(payload),
            }

            if mismatch == "sha256":
                result["sha256"] = "0" * 64

            elif mismatch == "size":
                result["size_bytes"] += 1

            return result

        request_patch = patch.object(
            backend,
            "_request",
            side_effect=remote_response,
        )

        self.remote_request = request_patch.start()
        self.addCleanup(request_patch.stop)

        factory_patch = patch(
            "security.enforcement.create_scanning_service",
            return_value=service,
        )

        self.scanning_factory = factory_patch.start()
        self.addCleanup(factory_patch.stop)

        def inspect(upload):

            verified = real_inspector(upload)

            self.verified_results.append(
                verified.result
            )

            self.assertEqual(
                verified.result.sha256,
                self.expected_hash,
            )

            self.assertEqual(
                verified.result.size_bytes,
                len(expected),
            )

            self.assertEqual(
                verified.content,
                expected,
            )

            return verified

        inspection_mock.side_effect = inspect
        self.integrated_inspection = inspection_mock

    def assert_scan_chain(self):

        self.integrated_inspection.assert_called_once()
        self.scanning_factory.assert_called_once()
        self.remote_request.assert_called_once()

        self.assertEqual(
            self.received_payloads,
            [self.expected_content],
        )

    def assert_clean_storage_chain(self, filename):

        self.assert_scan_chain()
        self.storage_save.assert_called_once()

        self.assertEqual(len(self.verified_results), 1)

        result = self.verified_results[0]

        self.assertEqual(result.status, ScanStatus.CLEAN)

        self.assertEqual(
            result.backend,
            "remote-clamav",
        )

        with self.storage.open(filename, "rb") as handle:
            stored = handle.read()

        self.assertEqual(stored, self.expected_content)

        self.assertEqual(
            hashlib.sha256(stored).hexdigest(),
            self.expected_hash,
        )

        self.assertEqual(
            len(stored),
            len(self.expected_content),
        )

        self.assert_no_incident()

    def assert_infected_chain(self, uploader, source):

        self.assert_scan_chain()
        self.storage_save.assert_not_called()

        self.assertEqual(self.verified_results, [])

        report = self.assert_incident(
            uploader,
            source,
            ScanStatus.INFECTED,
        )

        evidence = json.loads(report.evidence_snapshot)

        self.assertEqual(
            evidence["sha256"],
            self.expected_hash,
        )

        self.assertEqual(
            evidence["size_bytes"],
            len(self.expected_content),
        )

        self.assertEqual(
            evidence["scanner_backend"],
            "remote-clamav",
        )

        self.assertEqual(
            evidence["reason_code"],
            "MALWARE_DETECTED",
        )

        self.assertEqual(
            evidence["signature"],
            "Controlled.Integrated.Test",
        )

    def assert_protocol_rejection(self, result):

        self.assert_scan_chain()
        self.storage_save.assert_not_called()

        self.assertEqual(
            result.status,
            ScanStatus.ERROR,
        )

        self.assertEqual(
            result.reason_code,
            "SCANNER_PROTOCOL_ERROR",
        )

        self.assertFalse(result.requires_incident)
        self.assertEqual(self.verified_results, [])
        self.assert_no_incident()


class ProfileFingerprintTests(
    FingerprintAssertions,
    ProfileBase,
):

    def test_integrated_clean_profile_avatar(self):

        expected = self.make_image()

        self.install_integrated_scanner(
            self.inspect,
            inspect_avatar_upload,
            expected,
        )

        response = self.upload(expected)

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertNotEqual(
            self.profile.avatar.name,
            self.original_name,
        )

        self.assert_clean_storage_chain(
            self.profile.avatar.name,
        )

    def test_integrated_infected_profile_avatar(self):

        expected = self.make_image()

        self.install_integrated_scanner(
            self.inspect,
            inspect_avatar_upload,
            expected,
            status="INFECTED",
        )

        response = self.upload(expected)

        self.assert_upload_blocked(response)

        self.assert_infected_chain(
            self.user,
            "PROFILE_AVATAR",
        )

    def test_integrated_remote_fingerprint_mismatch(self):

        expected = self.make_image()

        self.install_integrated_scanner(
            self.inspect,
            inspect_avatar_upload,
            expected,
            mismatch="sha256",
        )

        response = self.upload(expected)

        self.assert_upload_blocked(response)

        self.assert_protocol_rejection(
            response.context["form"].avatar_security_result,
        )

    def test_integrated_remote_size_mismatch(self):

        expected = self.make_image()

        self.install_integrated_scanner(
            self.inspect,
            inspect_avatar_upload,
            expected,
            mismatch="size",
        )

        response = self.upload(expected)

        self.assert_upload_blocked(response)

        self.assert_protocol_rejection(
            response.context["form"].avatar_security_result,
        )


class AdminFingerprintTests(
    FingerprintAssertions,
    AdminBase,
):

    def test_integrated_clean_admin_avatar(self):

        with make_avatar() as upload:

            upload.seek(0)
            expected = upload.read()
            upload.seek(0)

            self.install_integrated_scanner(
                self.scanner,
                inspect_avatar_upload,
                expected,
            )

            response = self.submit(upload)

        self.assert_saved(response)

        self.profile.refresh_from_db()

        self.assertNotEqual(
            self.profile.avatar.name,
            self.old_name,
        )

        self.assert_clean_storage_chain(
            self.profile.avatar.name,
        )

    def test_integrated_infected_admin_avatar(self):

        with make_avatar() as upload:

            upload.seek(0)
            expected = upload.read()
            upload.seek(0)

            self.install_integrated_scanner(
                self.scanner,
                inspect_avatar_upload,
                expected,
                status="INFECTED",
            )

            response = self.submit(upload)

        self.assert_rejected(response)

        self.assert_infected_chain(
            self.superadmin,
            "ADMIN_AVATAR",
        )


class SupportFingerprintTests(
    FingerprintAssertions,
    SupportBase,
):

    def test_integrated_clean_support_screenshot(self):

        with make_screenshot() as upload:

            upload.seek(0)
            expected = upload.read()
            upload.seek(0)

            self.install_integrated_scanner(
                self.inspect,
                inspect_screenshot_upload,
                expected,
            )

            response = self.client.post(
                self.url,
                self.data(screenshot=upload),
            )

        self.assertEqual(response.status_code, 302)

        report = BugReport.objects.get()

        self.assertEqual(
            report.reporter_id,
            self.user.pk,
        )

        self.assert_clean_storage_chain(
            report.screenshot.name,
        )

    def test_integrated_infected_support_screenshot(self):

        with make_screenshot() as upload:

            upload.seek(0)
            expected = upload.read()
            upload.seek(0)

            self.install_integrated_scanner(
                self.inspect,
                inspect_screenshot_upload,
                expected,
                status="INFECTED",
            )

            response = self.client.post(
                self.url,
                self.data(screenshot=upload),
            )

        self.assert_blocked(response)

        self.assert_infected_chain(
            self.user,
            "SUPPORT_SCREENSHOT",
        )


class WorkspaceFingerprintTests(
    FingerprintAssertions,
    WorkspaceBase,
):

    def submit_integrated_upload(self):

        self.client.force_login(self.owner)

        with self.make_upload() as upload:

            return self.client.post(
                reverse(
                    "workspace:resource_upload",
                    kwargs={"slug": self.project.slug},
                ),
                {
                    "title": "Integrated fingerprint test",
                    "uploaded_file": upload,
                },
            )

    def test_integrated_clean_workspace_resource(self):

        self.install_integrated_scanner(
            self.scanner,
            inspect_workspace_upload,
            self.content,
        )

        response = self.submit_integrated_upload()

        self.assertEqual(response.status_code, 302)

        resource = WorkspaceResource.objects.get()

        self.assertEqual(
            resource.file_size,
            len(self.content),
        )

        self.assert_clean_storage_chain(
            resource.file.name,
        )

    def test_integrated_infected_workspace_resource(self):

        self.install_integrated_scanner(
            self.scanner,
            inspect_workspace_upload,
            self.content,
            status="INFECTED",
        )

        response = self.submit_integrated_upload()

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "uploaded_file",
            response.context["form"].errors,
        )

        self.assert_no_upload()

        self.assert_infected_chain(
            self.owner,
            "WORKSPACE_RESOURCE",
        )


# Explicit discovery prevents inherited regression tests
# from being executed again as part of this module.

INTEGRATED_TESTS = (
    (
        ProfileFingerprintTests,
        "test_integrated_clean_profile_avatar",
    ),
    (
        ProfileFingerprintTests,
        "test_integrated_infected_profile_avatar",
    ),
    (
        ProfileFingerprintTests,
        "test_integrated_remote_fingerprint_mismatch",
    ),
    (
        ProfileFingerprintTests,
        "test_integrated_remote_size_mismatch",
    ),
    (
        AdminFingerprintTests,
        "test_integrated_clean_admin_avatar",
    ),
    (
        AdminFingerprintTests,
        "test_integrated_infected_admin_avatar",
    ),
    (
        SupportFingerprintTests,
        "test_integrated_clean_support_screenshot",
    ),
    (
        SupportFingerprintTests,
        "test_integrated_infected_support_screenshot",
    ),
    (
        WorkspaceFingerprintTests,
        "test_integrated_clean_workspace_resource",
    ),
    (
        WorkspaceFingerprintTests,
        "test_integrated_infected_workspace_resource",
    ),
)


def load_tests(loader, standard_tests, pattern):

    return unittest.TestSuite(
        test_class(method)
        for test_class, method in INTEGRATED_TESTS
    )


del ProfileBase
del AdminBase
del SupportBase
del WorkspaceBase
