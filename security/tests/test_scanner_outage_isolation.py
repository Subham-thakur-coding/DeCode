"""Scanner outage isolation and HTTP upload recovery tests."""

import importlib
import unittest

from unittest.mock import patch

from django.urls import reverse

from profiles.test_avatar_security import make_avatar
from profiles.avatar_security import inspect_avatar_upload

from support.test_screenshot_security import make_screenshot
from support.screenshot_security import inspect_screenshot_upload
from support.models import BugReport

from workspace.upload_security import inspect_workspace_upload
from workspace.models import WorkspaceResource

from security.exceptions import ScannerUnavailableError
from security.results import ScanStatus

from security.tests.test_end_to_end_fingerprint import (
    ProfileFingerprintTests,
    AdminFingerprintTests,
    SupportFingerprintTests,
    WorkspaceFingerprintTests,
)


class RecoveryAssertions:

    def begin_outage(self):

        self.original_remote_response = (
            self.remote_request.side_effect
        )

        self.remote_request.side_effect = (
            ScannerUnavailableError(
                "Controlled scanner outage."
            )
        )

    def assert_outage_rejection(self):

        self.integrated_inspection.assert_called_once()
        self.scanning_factory.assert_called_once()
        self.remote_request.assert_called_once()
        self.storage_save.assert_not_called()

        self.assertEqual(
            self.verified_results,
            [],
        )

        self.assert_no_incident()

    def restore_scanner(self):

        self.remote_request.reset_mock()
        self.integrated_inspection.reset_mock()
        self.scanning_factory.reset_mock()
        self.storage_save.reset_mock()

        self.received_payloads.clear()
        self.verified_results.clear()

        self.remote_request.side_effect = (
            self.original_remote_response
        )


class ProfileRecoveryTests(
    RecoveryAssertions,
    ProfileFingerprintTests,
):

    def test_profile_upload_recovers_after_outage(self):

        expected = self.make_image()

        self.install_integrated_scanner(
            self.inspect,
            inspect_avatar_upload,
            expected,
        )

        self.begin_outage()

        response = self.upload(expected)

        self.assert_upload_blocked(response)

        result = response.context[
            "form"
        ].avatar_security_result

        self.assertEqual(
            result.status,
            ScanStatus.ERROR,
        )

        self.assertEqual(
            result.reason_code,
            "SCANNER_UNAVAILABLE",
        )

        self.assertFalse(result.requires_incident)

        self.assert_outage_rejection()

        self.restore_scanner()

        response = self.upload(expected)

        self.assertEqual(
            response.status_code,
            302,
        )

        self.profile.refresh_from_db()

        self.assertNotEqual(
            self.profile.avatar.name,
            self.original_name,
        )

        self.assert_clean_storage_chain(
            self.profile.avatar.name,
        )


class AdminRecoveryTests(
    RecoveryAssertions,
    AdminFingerprintTests,
):

    def test_admin_upload_recovers_after_outage(self):

        with make_avatar() as upload:

            upload.seek(0)
            expected = upload.read()
            upload.seek(0)

            self.install_integrated_scanner(
                self.scanner,
                inspect_avatar_upload,
                expected,
            )

            self.begin_outage()

            response = self.submit(upload)

        self.assert_rejected(response)

        self.assert_outage_rejection()

        self.restore_scanner()

        from django.core.files.uploadedfile import (
            SimpleUploadedFile,
        )

        with make_avatar() as sample:

            name = sample.name
            content_type = sample.content_type

        with SimpleUploadedFile(
            name,
            expected,
            content_type=content_type,
        ) as upload:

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


class SupportRecoveryTests(
    RecoveryAssertions,
    SupportFingerprintTests,
):

    def test_support_upload_recovers_after_outage(self):

        from django.core.files.uploadedfile import (
            SimpleUploadedFile,
        )

        with make_screenshot() as sample:

            sample.seek(0)
            expected = sample.read()
            name = sample.name
            content_type = sample.content_type

        self.install_integrated_scanner(
            self.inspect,
            inspect_screenshot_upload,
            expected,
        )

        self.begin_outage()

        with SimpleUploadedFile(
            name,
            expected,
            content_type=content_type,
        ) as upload:

            response = self.client.post(
                self.url,
                self.data(screenshot=upload),
            )

        self.assert_blocked(response)

        self.assert_outage_rejection()

        self.restore_scanner()

        with SimpleUploadedFile(
            name,
            expected,
            content_type=content_type,
        ) as upload:

            response = self.client.post(
                self.url,
                self.data(screenshot=upload),
            )

        self.assertEqual(
            response.status_code,
            302,
        )

        report = BugReport.objects.get()

        self.assertEqual(
            report.reporter_id,
            self.user.pk,
        )

        self.assert_clean_storage_chain(
            report.screenshot.name,
        )


class WorkspaceRecoveryTests(
    RecoveryAssertions,
    WorkspaceFingerprintTests,
):

    def test_workspace_upload_recovers_after_outage(self):

        self.install_integrated_scanner(
            self.scanner,
            inspect_workspace_upload,
            self.content,
        )

        self.begin_outage()

        response = self.submit_integrated_upload()

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertIn(
            "uploaded_file",
            response.context["form"].errors,
        )

        self.assert_no_upload()

        self.assert_outage_rejection()

        self.restore_scanner()

        response = self.submit_integrated_upload()

        self.assertEqual(
            response.status_code,
            302,
        )

        resource = WorkspaceResource.objects.get()

        self.assertEqual(
            resource.file_size,
            len(self.content),
        )

        self.assert_clean_storage_chain(
            resource.file.name,
        )


RECOVERY_TESTS = (
    (
        ProfileRecoveryTests,
        "test_profile_upload_recovers_after_outage",
    ),
    (
        AdminRecoveryTests,
        "test_admin_upload_recovers_after_outage",
    ),
    (
        SupportRecoveryTests,
        "test_support_upload_recovers_after_outage",
    ),
    (
        WorkspaceRecoveryTests,
        "test_workspace_upload_recovers_after_outage",
    ),
)


# Discover a small selection of existing positive-path
# regression tests. No unrelated full suites are repeated.





FIXED_ISOLATION_FIXTURES = (
    (
        'homepage',
        'core.test_account_restrictions',
        'CoreAccountRestrictionTests',
        'test_authenticated_user_can_access_homepage',
    ),
    (
        'login',
        'accounts.test_account_restrictions',
        'AccountRestrictionSecurityTests',
        'test_restricted_user_can_access_login_page',
    ),
    (
        'connections',
        'connections.test_account_restrictions',
        'ConnectionAccountRestrictionTests',
        'test_unrestricted_recipient_can_accept_request',
    ),
    (
        'community',
        'community.tests.test_comments',
        'CommunityCommentTests',
        'test_authenticated_user_can_create_comment',
    ),
    (
        'direct_messaging',
        'chat.test_account_restrictions',
        'ChatAccountRestrictionTests',
        'test_chat_restriction_blocks_direct_message',
    ),
    (
        'group_messaging',
        'chat.test_websockets',
        'ChatWebSocketTests',
        'test_group_message_sync_returns_missed_messages',
    ),
    (
        'workspace',
        'workspace.tests.test_workspace_kanban_json',
        'KanbanJSONEndpointTests',
        'test_assigned_member_can_update_task',
    ),
    (
        'existing_downloads',
        'support.test_appwrite_screenshot_downloads',
        'AppwriteScreenshotDownloadTests',
        'test_authorized_admin_can_download',
    ),
    (
        'text_only_support',
        'support.test_screenshot_enforcement',
        'ScreenshotEnforcementTests',
        'test_report_without_screenshot_works_during_outage',
    ),
)


def make_isolated_test(
    group,
    module_name,
    class_name,
    method_name,
):

    module = importlib.import_module(
        module_name
    )

    base = getattr(
        module,
        class_name,
    )

    if not issubclass(
        base,
        unittest.TestCase,
    ):
        raise TypeError(
            f"Unsupported test fixture: {class_name}"
        )

    original = getattr(
        base,
        method_name,
    )

    def isolated(self):

        with patch(
            "security.enforcement.create_scanning_service",
            side_effect=ScannerUnavailableError(
                "Controlled platform scanner outage."
            ),
        ) as scanner_factory:

            with patch(
                "security.backends.remote."
                "RemoteScannerBackend._request",
                side_effect=ScannerUnavailableError(
                    "Controlled remote scanner outage."
                ),
            ) as remote_request:

                original(self)

                scanner_factory.assert_not_called()
                remote_request.assert_not_called()

    isolated.__name__ = (
        f"test_isolation_{group}"
    )

    isolated.__doc__ = (
        f"Reuse {module_name}."
        f"{class_name}.{method_name}"
    )

    isolated_class = type(
        f"Isolation_{group}",
        (base,),
        {
            "__module__": __name__,
            isolated.__name__: isolated,
        },
    )

    return isolated_class(
        isolated.__name__
    )


def load_tests(loader, standard_tests, pattern):
    """Load only the explicitly verified isolation scenarios."""

    suite = unittest.TestSuite()

    for test_class, method_name in RECOVERY_TESTS:
        suite.addTest(test_class(method_name))

    if len(RECOVERY_TESTS) != 4:
        raise RuntimeError(
            "Unexpected HTTP recovery test count."
        )

    for fixture in FIXED_ISOLATION_FIXTURES:
        suite.addTest(make_isolated_test(*fixture))

    if suite.countTestCases() != 13:
        raise RuntimeError(
            "Unexpected original isolation test count."
        )

    return suite


# Prevent imported fingerprint classes from being
# discovered as additional test cases.

del ProfileFingerprintTests
del AdminFingerprintTests
del SupportFingerprintTests
del WorkspaceFingerprintTests
