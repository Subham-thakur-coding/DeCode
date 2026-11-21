"""Fast tests for the bounded combined maintenance command; no DB or network."""

from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

MODULE = "workspace.management.commands.process_maintenance_batch"


class MaintenanceBatchCommandTests(SimpleTestCase):
    @patch(f"{MODULE}.process_due_outbox_jobs", return_value={"sent": 2})
    @patch(f"{MODULE}.reconcile_expired_upload_recoveries", return_value=1)
    @patch(f"{MODULE}.process_storage_deletion_batch", return_value=3)
    def test_runs_all_three_batches(self, deletion, recovery, newsletter):
        output = StringIO()
        call_command("process_maintenance_batch", "--deletion-limit", "7", "--newsletter-limit", "8", stdout=output)
        deletion.assert_called_once_with(limit=7)
        recovery.assert_called_once_with()
        newsletter.assert_called_once_with(limit=8)
        self.assertIn("Maintenance batch completed", output.getvalue())

    @patch(f"{MODULE}.process_due_outbox_jobs")
    @patch(f"{MODULE}.reconcile_expired_upload_recoveries")
    @patch(f"{MODULE}.process_storage_deletion_batch")
    def test_rejects_invalid_limits_without_work(self, deletion, recovery, newsletter):
        for args in (("--deletion-limit", "0"), ("--newsletter-limit", "101")):
            with self.assertRaises(CommandError):
                call_command("process_maintenance_batch", *args)
        deletion.assert_not_called()
        recovery.assert_not_called()
        newsletter.assert_not_called()

    @patch(f"{MODULE}.process_due_outbox_jobs", return_value={"sent": 1})
    @patch(f"{MODULE}.reconcile_expired_upload_recoveries", return_value=0)
    @patch(f"{MODULE}.process_storage_deletion_batch", side_effect=RuntimeError("secret-value"))
    def test_other_jobs_continue_and_error_is_redacted(self, deletion, recovery, newsletter):
        with self.assertRaises(CommandError) as captured:
            call_command("process_maintenance_batch", stdout=StringIO())
        self.assertNotIn("secret-value", str(captured.exception))
        recovery.assert_called_once()
        newsletter.assert_called_once()

    @patch(f"{MODULE}.process_due_outbox_jobs", side_effect=RuntimeError("sensitive"))
    @patch(f"{MODULE}.reconcile_expired_upload_recoveries", return_value=0)
    @patch(f"{MODULE}.process_storage_deletion_batch", return_value=0)
    def test_newsletter_failure_fails_command(self, deletion, recovery, newsletter):
        with self.assertRaises(CommandError) as captured:
            call_command("process_maintenance_batch", stdout=StringIO())
        self.assertNotIn("sensitive", str(captured.exception))
