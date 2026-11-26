from contextlib import ExitStack
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from media_security.maintenance import process_media_maintenance


MODULE = "media_security.maintenance"
COMMAND = "workspace.management.commands.process_maintenance_batch"


class MediaMaintenanceTests(SimpleTestCase):

    def setUp(self):

        stack = ExitStack()

        self.addCleanup(stack.close)

        def mock(name, **kwargs):

            return stack.enter_context(
                patch(f"{MODULE}.{name}", **kwargs)
            )

        self.guard = mock("require_autocommit")

        self.chat = mock(
            "recover_chat_orphans",
            return_value={"scheduled": 1},
        )

        self.community = mock(
            "recover_community_orphans",
            return_value={"scheduled": 2},
        )

        self.cleanup = mock(
            "recover_pending_cleanup",
            return_value={"released": 3},
        )

        self.inspection = mock(
            "inspect_interrupted_uploads",
            return_value={
                "stale_reserved": 1,
                "retained_bytes": 100,
                "automatic_release": False,
                "reservations": [
                    {"id": "private-reservation-id"}
                ],
            },
        )

    def test_default_mode_is_read_only(self):

        result = process_media_maintenance()

        self.assertFalse(result["executed"])

        for operation in (
            self.chat,
            self.community,
            self.cleanup,
        ):

            operation.assert_called_once_with(
                limit=10,
                execute=False,
            )

        self.inspection.assert_called_once_with(limit=10)

    def test_execute_mode_runs_all_batches(self):

        result = process_media_maintenance(
            limit=5,
            execute=True,
        )

        self.assertTrue(result["executed"])
        self.assertEqual(result["errors"], [])

        for operation in (
            self.chat,
            self.community,
            self.cleanup,
        ):

            operation.assert_called_once_with(
                limit=5,
                execute=True,
            )

        self.inspection.assert_called_once_with(limit=5)

    def test_invalid_limits_rejected(self):

        for limit in (0, -1, 26, True, None, "10"):

            with self.assertRaises(ValueError):

                process_media_maintenance(limit=limit)

        self.chat.assert_not_called()
        self.cleanup.assert_not_called()

    def test_invalid_execution_flags_rejected(self):

        for execute in (1, "true", None):

            with self.assertRaises(ValueError):

                process_media_maintenance(
                    execute=execute
                )

        self.chat.assert_not_called()

    def test_failure_does_not_block_other_batches(self):

        self.chat.side_effect = RuntimeError(
            "private error details"
        )

        with self.assertLogs(MODULE, level="ERROR") as logs:

            result = process_media_maintenance(
                execute=True
            )

        self.assertEqual(
            result["errors"],
            ["chat_orphans"],
        )

        self.community.assert_called_once()
        self.cleanup.assert_called_once()
        self.inspection.assert_called_once()

        self.assertNotIn(
            "private error details",
            str(logs.output),
        )

    def test_private_identifiers_are_excluded(self):

        result = process_media_maintenance()

        self.assertNotIn(
            "private-reservation-id",
            str(result),
        )

        self.assertFalse(
            result["batches"]["interrupted_uploads"][
                "automatic_release"
            ]
        )

    def test_autocommit_guard_blocks_work(self):

        self.guard.side_effect = RuntimeError(
            "Invalid transaction context."
        )

        with self.assertRaises(RuntimeError):

            process_media_maintenance(execute=True)

        self.chat.assert_not_called()
        self.cleanup.assert_not_called()


class MediaMaintenanceCommandTests(SimpleTestCase):

    def setUp(self):

        stack = ExitStack()

        self.addCleanup(stack.close)

        def mock(name, **kwargs):

            return stack.enter_context(
                patch(f"{COMMAND}.{name}", **kwargs)
            )

        self.deletion = mock(
            "process_storage_deletion_batch",
            return_value=1,
        )

        self.recovery = mock(
            "reconcile_expired_upload_recoveries",
            return_value=1,
        )

        self.newsletter = mock(
            "process_due_outbox_jobs",
            return_value={"sent": 1},
        )

        self.media = mock(
            "process_media_maintenance",
            return_value={
                "errors": [],
                "batches": {
                    "interrupted_uploads": {
                        "stale_reserved": 1,
                        "retained_bytes": 100,
                        "automatic_release": False,
                    }
                },
            },
        )

    def test_existing_scheduler_behavior_preserved(self):

        call_command(
            "process_maintenance_batch",
            stdout=StringIO(),
        )

        self.deletion.assert_called_once_with(limit=25)
        self.recovery.assert_called_once_with()
        self.newsletter.assert_called_once_with(limit=20)
        self.media.assert_not_called()

    def test_media_enabled_explicitly(self):

        output = StringIO()

        call_command(
            "process_maintenance_batch",
            "--include-media",
            "--media-limit",
            "5",
            stdout=output,
        )

        self.media.assert_called_once_with(
            limit=5,
            execute=True,
        )

        self.assertIn(
            "Quota retained.",
            output.getvalue(),
        )

    def test_invalid_media_limit_blocks_all_work(self):

        with self.assertRaises(CommandError):

            call_command(
                "process_maintenance_batch",
                "--media-limit",
                "26",
                stdout=StringIO(),
            )

        self.deletion.assert_not_called()
        self.recovery.assert_not_called()
        self.newsletter.assert_not_called()
        self.media.assert_not_called()

    def test_media_failure_reports_command_error(self):

        self.media.return_value = {
            "errors": ["pending_cleanup"],
            "batches": {},
        }

        with self.assertRaisesRegex(
            CommandError,
            "media pending_cleanup",
        ):

            call_command(
                "process_maintenance_batch",
                "--include-media",
                stdout=StringIO(),
            )

        self.deletion.assert_called_once()
        self.newsletter.assert_called_once()

    def test_workspace_failure_does_not_block_media(self):

        self.deletion.side_effect = RuntimeError(
            "Simulated workspace failure."
        )

        with self.assertRaisesRegex(
            CommandError,
            "storage deletion",
        ):

            call_command(
                "process_maintenance_batch",
                "--include-media",
                stdout=StringIO(),
            )

        self.recovery.assert_called_once()
        self.newsletter.assert_called_once()
        self.media.assert_called_once()
