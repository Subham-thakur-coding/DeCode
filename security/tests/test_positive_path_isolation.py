"""Deterministic positive-path scanner outage isolation."""

import unittest

from contextlib import contextmanager
from unittest.mock import patch

from security.exceptions import ScannerUnavailableError

from accounts.test_registration_redirect import (
    RegistrationRedirectTests,
)

from community.tests.test_views import (
    CommunityFeedTests,
)

from chat.tests import MessageSecurityTests

from workspace.tests.test_resource_downloads import (
    WorkspaceResourceDownloadTests,
)


@contextmanager
def scanner_outage():

    with patch(
        "security.enforcement.create_scanning_service",
        side_effect=ScannerUnavailableError(
            "Controlled scanner outage."
        ),
    ) as factory:

        with patch(
            "security.backends.remote."
            "RemoteScannerBackend._request",
            side_effect=ScannerUnavailableError(
                "Controlled remote scanner outage."
            ),
        ) as remote:

            yield

            factory.assert_not_called()
            remote.assert_not_called()


class RegistrationIsolationTests(
    RegistrationRedirectTests
):

    def test_registration_succeeds_during_outage(self):

        with scanner_outage():

            super().test_valid_registration_redirects_to_login()


class CommunityIsolationTests(
    CommunityFeedTests
):

    def test_post_creation_succeeds_during_outage(self):

        with scanner_outage():

            super().test_authenticated_user_can_create_post()


class MessagingIsolationTests(
    MessageSecurityTests
):

    def test_direct_message_succeeds_during_outage(self):

        with scanner_outage():

            super().test_direct_message_is_saved()

    def test_group_message_succeeds_during_outage(self):

        with scanner_outage():

            super().test_group_member_can_send_message()


class DownloadIsolationTests(
    WorkspaceResourceDownloadTests
):

    def test_existing_download_succeeds_during_outage(self):

        # Prepare the approved resource before the outage.
        resource = self.create_file()

        self.client.force_login(self.member)

        with scanner_outage():

            response = self.client.get(
                self.download_url(resource)
            )

            try:

                self.assertEqual(
                    response.status_code,
                    200,
                )

                self.assertEqual(
                    self.read_download(response),
                    self.file_contents,
                )

            finally:

                response.close()


SELECTED_TESTS = (
    (
        RegistrationIsolationTests,
        "test_registration_succeeds_during_outage",
    ),
    (
        CommunityIsolationTests,
        "test_post_creation_succeeds_during_outage",
    ),
    (
        MessagingIsolationTests,
        "test_direct_message_succeeds_during_outage",
    ),
    (
        MessagingIsolationTests,
        "test_group_message_succeeds_during_outage",
    ),
    (
        DownloadIsolationTests,
        "test_existing_download_succeeds_during_outage",
    ),
)


def load_tests(loader, standard_tests, pattern):

    suite = unittest.TestSuite()

    for test_class, method in SELECTED_TESTS:

        suite.addTest(test_class(method))

    if suite.countTestCases() != 5:

        raise RuntimeError(
            "Unexpected isolation test count."
        )

    return suite


del RegistrationRedirectTests
del CommunityFeedTests
del MessageSecurityTests
del WorkspaceResourceDownloadTests
