
"""
Ownership regression tests for exact workspace uploads.

These tests verify that failed-upload cleanup does not
remove a replacement file when the original upload's
destination pathname has changed.

All filesystem operations use temporary directories.
No live Appwrite requests are performed.
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.test import SimpleTestCase

from workspace.storage import WorkspacePrivateStorage

from security.tests.approved_uploads import (
    approved_fixture_file,
    interrupted_approved_fixture,
)


class WorkspaceExactUploadOwnershipTests(SimpleTestCase):

    def test_failed_post_write_cleanup_preserves_replacement(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/ownership.txt"

            destination = (
                Path(directory)
                / "projects"
                / "42"
                / "resources"
                / "ownership.txt"
            )

            replacement = (
                Path(directory)
                / "replacement.txt"
            )

            replacement.write_bytes(
                b"Unrelated replacement file"
            )

            original_chmod = os.chmod

            def replace_then_fail(path, mode):
                os.replace(
                    replacement,
                    destination,
                )
                raise OSError(
                    "Simulated post-write failure"
                )

            with patch(
                "workspace.storage.os.chmod",
                side_effect=replace_then_fail,
            ):
                with patch.object(
                    __import__(
                        "django.conf",
                        fromlist=["settings"],
                    ).settings,
                    "FILE_UPLOAD_PERMISSIONS",
                    0o600,
                ):
                    with self.assertRaises(OSError):
                        storage.save_exact(
                            name,
                            approved_fixture_file(ContentFile(b"Original upload")),
                        )

            self.assertTrue(
                destination.exists(),
                "Cleanup must not delete an unrelated replacement."
            )

            self.assertEqual(
                destination.read_bytes(),
                b"Unrelated replacement file",
            )

    def test_failed_write_removes_owned_partial_file(self):
        class InterruptedContent(ContentFile):
            def chunks(self, chunk_size=None):
                yield b"partial"
                raise OSError(
                    "Simulated upload interruption"
                )

        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/partial.txt"

            real_fdopen = os.fdopen

            def interrupted_fdopen(fd, mode):
                handle = real_fdopen(fd, mode)

                class InterruptedWriter:
                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        handle.close()

                    def write(self, data):
                        handle.write(data[:1])
                        handle.flush()
                        raise OSError("Simulated disk write failure")

                return InterruptedWriter()

            with patch("workspace.storage.os.fdopen", side_effect=interrupted_fdopen):
                with self.assertRaises(OSError):
                    storage.save_exact(
                        name,
                        approved_fixture_file(b'payload'),
                    )

            self.assertFalse(
                storage.exists(name)
            )
