
"""
Tests for the newsletter outbox management command.

Run:
    python manage.py test newsletter.test_outbox_command -v 2
"""

from io import StringIO
from unittest.mock import patch

from django.core.management import (
    call_command,
    CommandError,
)
from django.test import SimpleTestCase


COMMAND = "process_newsletter_outbox"


class NewsletterOutboxCommandTests(SimpleTestCase):

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_default_limit(self, mock_process):
        mock_process.return_value = {
            "sent": 0,
            "retry": 0,
            "failed": 0,
            "skipped": 0,
            "recovered": 0,
        }

        output = StringIO()

        call_command(
            COMMAND,
            stdout=output,
        )

        mock_process.assert_called_once_with(
            limit=20
        )

        self.assertIn(
            "Newsletter outbox batch completed.",
            output.getvalue(),
        )

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_custom_limit(self, mock_process):
        mock_process.return_value = {
            "sent": 1,
            "retry": 2,
            "failed": 3,
            "skipped": 4,
            "recovered": 5,
        }

        output = StringIO()

        call_command(
            COMMAND,
            limit=50,
            stdout=output,
        )

        mock_process.assert_called_once_with(
            limit=50
        )

        text = output.getvalue()

        self.assertIn("Sent: 1", text)
        self.assertIn("Retry scheduled: 2", text)
        self.assertIn("Failed: 3", text)
        self.assertIn("Skipped: 4", text)
        self.assertIn("Recovered: 5", text)

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_minimum_limit(self, mock_process):
        mock_process.return_value = {
            "sent": 0,
            "retry": 0,
            "failed": 0,
            "skipped": 0,
            "recovered": 0,
        }

        call_command(
            COMMAND,
            limit=1,
            stdout=StringIO(),
        )

        mock_process.assert_called_once_with(
            limit=1
        )

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_maximum_limit(self, mock_process):
        mock_process.return_value = {
            "sent": 0,
            "retry": 0,
            "failed": 0,
            "skipped": 0,
            "recovered": 0,
        }

        call_command(
            COMMAND,
            limit=100,
            stdout=StringIO(),
        )

        mock_process.assert_called_once_with(
            limit=100
        )

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_zero_limit_rejected(self, mock_process):
        with self.assertRaises(CommandError):
            call_command(
                COMMAND,
                limit=0,
                stdout=StringIO(),
            )

        mock_process.assert_not_called()

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_negative_limit_rejected(self, mock_process):
        with self.assertRaises(CommandError):
            call_command(
                COMMAND,
                limit=-1,
                stdout=StringIO(),
            )

        mock_process.assert_not_called()

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_excessive_limit_rejected(self, mock_process):
        with self.assertRaises(CommandError):
            call_command(
                COMMAND,
                limit=101,
                stdout=StringIO(),
            )

        mock_process.assert_not_called()

    @patch(
        "newsletter.management.commands."
        "process_newsletter_outbox.process_due_outbox_jobs"
    )
    def test_processing_error_raises_command_error(
        self,
        mock_process,
    ):
        mock_process.side_effect = RuntimeError(
            "Simulated database failure"
        )

        with self.assertRaisesRegex(
            CommandError,
            "Newsletter outbox processing failed",
        ):
            call_command(
                COMMAND,
                stdout=StringIO(),
            )

        mock_process.assert_called_once_with(
            limit=20
        )
