
"""
Adversarial tests for exact-filename workspace uploads.

Tests exercise local storage collision protection, failed
writes, concurrent uploads, and symlink path safety.

All files are isolated in temporary directories.
No live Appwrite requests are performed.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.test import SimpleTestCase

from workspace.storage import WorkspacePrivateStorage

from security.tests.approved_uploads import (
    approved_fixture_file,
    interrupted_approved_fixture,
)


class FailingContent(ContentFile):
    """
    Simulate a file that fails after yielding one chunk.
    """

    def chunks(self, chunk_size=None):
        yield b"partial private data"
        raise OSError("Simulated interrupted upload")


class WorkspaceExactUploadSecurityTests(SimpleTestCase):

    def test_interrupted_write_removes_partial_file(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/interrupted.txt"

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
                        approved_fixture_file(b'example'),
                    )

            self.assertFalse(
                storage.exists(name)
            )

    def test_existing_file_survives_failed_collision(self):
        with TemporaryDirectory() as directory:
            storage = WorkspacePrivateStorage(
                location=directory,
            )

            name = "projects/42/resources/existing.txt"
            original = b"Original content"

            storage.save_exact(
                name,
                approved_fixture_file(ContentFile(original)),
            )

            with self.assertRaises(FileExistsError):
                storage.save_exact(
                    name,
                    interrupted_approved_fixture(b"replacement"),
                )

            with storage.open(name, "rb") as handle:
                self.assertEqual(
                    handle.read(),
                    original,
                )

    def test_concurrent_same_name_only_one_succeeds(self):
        with TemporaryDirectory() as directory:
            name = "projects/42/resources/concurrent.txt"
            barrier = threading.Barrier(2)

            def upload(payload):
                storage = WorkspacePrivateStorage(
                    location=directory,
                )

                barrier.wait(timeout=10)

                try:
                    storage.save_exact(
                        name,
                        approved_fixture_file(ContentFile(payload)),
                    )
                    return "created"
                except FileExistsError:
                    return "collision"

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(
                    pool.map(
                        upload,
                        [b"first", b"second"],
                    )
                )

            self.assertCountEqual(
                results,
                ["created", "collision"],
            )

            storage = WorkspacePrivateStorage(
                location=directory,
            )

            with storage.open(name, "rb") as handle:
                self.assertIn(
                    handle.read(),
                    [b"first", b"second"],
                )

    def test_symlink_directory_escape_is_rejected(self):
        with TemporaryDirectory() as directory:
            with TemporaryDirectory() as outside:
                root = Path(directory)
                link = root / "projects"

                try:
                    os.symlink(
                        outside,
                        link,
                        target_is_directory=True,
                    )
                except (OSError, NotImplementedError):
                    self.skipTest(
                        "Directory symlinks are unavailable."
                    )

                storage = WorkspacePrivateStorage(
                    location=directory,
                )

                with self.assertRaises(
                    SuspiciousFileOperation
                ):
                    storage.save_exact(
                        "projects/42/resources/escape.txt",
                        approved_fixture_file(ContentFile(b"private")),
                    )

                self.assertFalse(
                    (
                        Path(outside)
                        / "42"
                        / "resources"
                        / "escape.txt"
                    ).exists()
                )

    def test_existing_destination_symlink_is_not_overwritten(self):
        with TemporaryDirectory() as directory:
            with TemporaryDirectory() as outside:
                root = Path(directory)
                destination = (
                    root
                    / "projects"
                    / "42"
                    / "resources"
                    / "linked.txt"
                )

                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                outside_file = (
                    Path(outside) / "important.txt"
                )
                outside_file.write_bytes(
                    b"Do not overwrite"
                )

                try:
                    os.symlink(
                        outside_file,
                        destination,
                    )
                except (OSError, NotImplementedError):
                    self.skipTest(
                        "File symlinks are unavailable."
                    )

                storage = WorkspacePrivateStorage(
                    location=directory,
                )

                with self.assertRaises(
                    FileExistsError
                ):
                    storage.save_exact(
                        "projects/42/resources/linked.txt",
                        approved_fixture_file(ContentFile(b"replacement")),
                    )

                self.assertEqual(
                    outside_file.read_bytes(),
                    b"Do not overwrite",
                )

    def test_unexpected_cloud_filename_is_rejected(self):
        with patch.dict(
            os.environ,
            {"DECODE_USE_APPWRITE_STORAGE": "true"},
        ):
            storage = WorkspacePrivateStorage()

            name = "projects/42/resources/exact.txt"

            with patch.object(
                storage.cloud_storage,
                "_save",
                return_value=(
                    "projects/42/resources/renamed.txt"
                ),
            ):
                with self.assertRaises(
                    SuspiciousFileOperation
                ):
                    storage.save_exact(
                        name,
                        approved_fixture_file(ContentFile(b"private")),
                    )
