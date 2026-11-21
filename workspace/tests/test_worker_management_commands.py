"""Focused command tests; no physical storage or Appwrite requests."""

from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase


class WorkspaceWorkerCommandTests(SimpleTestCase):
    @patch(
        "workspace.management.commands.process_storage_deletions."
        "process_storage_deletion_batch", return_value=3
    )
    def test_deletion_batch_command(self, mocked):
        output = StringIO()
        call_command("process_storage_deletions", "--limit", "7", stdout=output)
        mocked.assert_called_once_with(limit=7)
        self.assertIn("Processed: 3", output.getvalue())

    @patch(
        "workspace.management.commands.process_storage_deletions."
        "process_storage_deletion_batch"
    )
    def test_invalid_deletion_limit_is_rejected(self, mocked):
        with self.assertRaises(CommandError):
            call_command("process_storage_deletions", "--limit", "0")
        mocked.assert_not_called()

    @patch(
        "workspace.management.commands.process_storage_deletions."
        "process_storage_deletion_batch", side_effect=RuntimeError("private")
    )
    def test_deletion_error_is_wrapped(self, mocked):
        with self.assertRaises(CommandError) as captured:
            call_command("process_storage_deletions")
        self.assertNotIn("private", str(captured.exception))

    @patch(
        "workspace.management.commands.reconcile_storage_upload_leases."
        "reconcile_expired_upload_recoveries", return_value=2
    )
    def test_reconcile_command(self, mocked):
        output = StringIO()
        call_command("reconcile_storage_upload_leases", stdout=output)
        mocked.assert_called_once_with()
        self.assertIn("Reconciled: 2", output.getvalue())
