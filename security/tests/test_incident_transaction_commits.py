"""Verify security incident persistence across HTTP transaction boundaries."""

import inspect
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TransactionTestCase

from moderation.models import (
    ModerationReport,
    ModerationAuditLog,
)
from notifications.models import Notification

from security.tests import test_http_incident_lifecycle as lifecycle
from profiles import test_admin_avatar_security as admin_tests
from profiles import test_avatar_http_security as profile_tests
from support import test_screenshot_enforcement as support_tests
from workspace.tests import test_resource_malware_enforcement as workspace_tests


class CommitAssertions(lifecycle.IncidentAssertions):

    def assert_transaction_finished(self):
        self.assertTrue(connection.get_autocommit())
        self.assertFalse(connection.in_atomic_block)
        self.assertFalse(connection.needs_rollback)

    def assert_committed_incident(self, callback):
        self.assert_transaction_finished()

        committed = []

        from security import incident_handlers

        original = incident_handlers.record_upload_incident

        def observe_commit(**kwargs):
            report = original(**kwargs)

            if report is not None:
                report_id = report.pk

                transaction.on_commit(
                    lambda: committed.append(report_id)
                )

            return report

        with patch(
            "security.incident_handlers.record_upload_incident",
            side_effect=observe_commit,
        ):
            callback()

        self.assert_transaction_finished()

        self.assertEqual(len(committed), 1)

        report = ModerationReport.objects.get(
            pk=committed[0],
        )

        self.assertEqual(
            report.status,
            ModerationReport.Status.PENDING,
        )

        self.assertEqual(
            ModerationAuditLog.objects.filter(
                report=report,
                event_type="MALWARE_UPLOAD_BLOCKED",
            ).count(),
            1,
        )

        self.assertEqual(
            Notification.objects.filter(
                event_key=f"security:upload-incident:{report.pk}",
            ).count(),
            1,
        )

    def assert_completed_without_incident(self, callback):
        self.assert_transaction_finished()

        callback()

        self.assert_transaction_finished()
        self.assert_no_incident()


def build_transaction_suite(
    name,
    fixture_class,
    lifecycle_class,
):
    """Reuse fixture helpers without inheriting TestCase or its tests."""

    attributes = {
        "__module__": __name__,
    }

    for attribute, value in vars(fixture_class).items():

        if attribute.startswith("__"):
            continue

        if attribute.startswith("test_"):
            # Existing test methods are callable helpers only.
            attributes[f"_fixture_{attribute}"] = value
            continue

        if attribute in {"setUp", "setUpTestData"}:
            continue

        if inspect.isfunction(value) or isinstance(
            value,
            (staticmethod, classmethod),
        ):
            attributes[attribute] = value

    if "submit_http_upload" in vars(lifecycle_class):
        attributes["submit_http_upload"] = (
            lifecycle_class.submit_http_upload
        )

    def setUp(self):
        setup_data = vars(fixture_class).get("setUpTestData")

        if setup_data is not None:
            setup_data.__func__(type(self))

        fixture_class.setUp(self)

        self.assert_transaction_finished()

    attributes["setUp"] = setUp

    # Existing lifecycle methods call selected fixture tests by
    # their original names. Expose those names as instance-level
    # helpers, not discoverable class-level test methods.

    def __getattr__(self, attribute):
        if attribute.startswith("test_"):
            helper = getattr(
                self,
                f"_fixture_{attribute}",
                None,
            )

            if helper is not None:
                return helper

        raise AttributeError(attribute)

    attributes["__getattr__"] = __getattr__

    def test_infected_commit(self):
        self.assert_committed_incident(
            lambda: lifecycle_class.test_lifecycle_infected(self)
        )

    def test_suspicious_commit(self):
        self.assert_committed_incident(
            lambda: lifecycle_class.test_lifecycle_suspicious(self)
        )

    def test_outage_no_incident(self):
        self.assert_completed_without_incident(
            lambda: lifecycle_class.test_lifecycle_outage(self)
        )

    def test_persistence_failure_rollback(self):
        self.assert_completed_without_incident(
            lambda: lifecycle_class.test_lifecycle_persistence_failure(self)
        )

    attributes.update({
        "test_infected_commit": test_infected_commit,
        "test_suspicious_commit": test_suspicious_commit,
        "test_outage_no_incident": test_outage_no_incident,
        "test_persistence_failure_rollback": (
            test_persistence_failure_rollback
        ),
    })

    return type(
        name,
        (CommitAssertions, TransactionTestCase),
        attributes,
    )


ProfileIncidentCommitTests = build_transaction_suite(
    "ProfileIncidentCommitTests",
    profile_tests.AvatarHTTPSecurityTests,
    lifecycle.ProfileIncidentHTTPTests,
)

AdminIncidentCommitTests = build_transaction_suite(
    "AdminIncidentCommitTests",
    admin_tests.AdminAvatarSecurityTests,
    lifecycle.AdminIncidentHTTPTests,
)

SupportIncidentCommitTests = build_transaction_suite(
    "SupportIncidentCommitTests",
    support_tests.ScreenshotEnforcementTests,
    lifecycle.SupportIncidentHTTPTests,
)

WorkspaceIncidentCommitTests = build_transaction_suite(
    "WorkspaceIncidentCommitTests",
    workspace_tests.WorkspaceMalwareEnforcementTests,
    lifecycle.WorkspaceIncidentHTTPTests,
)
