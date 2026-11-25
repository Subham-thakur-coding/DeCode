
"""
DeCode - Appwrite ambiguous upload cleanup security tests.

Step 31D-3DM-15L-8H-2C

Security contract:
An upload failure must not delete a remote object merely
because its deterministic file ID matches the upload path.

A successful earlier chunk does not establish that the
current remote object still belongs to this upload.

These tests use mocks only. No live Appwrite requests.
"""

import io
from unittest.mock import patch

from django.test import SimpleTestCase

from config.appwrite_client import AppwriteClient

from security.tests.approved_uploads import approved_fixture_file


class AppwriteAmbiguousUploadCleanupTests(SimpleTestCase):
    """
    Verify fail-closed behavior after an ambiguous chunk
    upload failure.
    """

    FILE_ID = "ws_" + ("a" * 32)

    def make_client(self):
        """
        Construct without requiring live Appwrite credentials.

        All network-capable methods used by these tests
        are replaced with mocks.
        """
        return object.__new__(AppwriteClient)

    def test_later_chunk_failure_does_not_delete_ambiguous_object(
        self,
    ):
        """
        A successful first chunk followed by a failed second
        chunk does not authorize deletion of the file ID.

        The object could have been replaced, or the failure
        could have left remote ownership ambiguous.
        """
        client = self.make_client()

        payload = b"abcdefgh"

        def upload_chunk(*args, **kwargs):
            if kwargs["start"] == 0:
                return {"$id": self.FILE_ID}

            raise OSError(
                "Simulated ambiguous second-chunk failure"
            )

        with patch.object(
            client,
            "CHUNK_SIZE",
            4,
        ):
            with patch.object(
                client,
                "_upload_chunk",
                side_effect=upload_chunk,
            ) as mocked_upload:
                with patch.object(
                    client,
                    "delete_file",
                ) as mocked_delete:
                    with self.assertRaises(OSError):
                        client.upload_stream(
                            file_id=self.FILE_ID,
                            stream=approved_fixture_file(payload),
                            size=len(payload),
                            filename="example.txt",
                        )

        self.assertEqual(
            mocked_upload.call_count,
            2,
        )

        mocked_delete.assert_not_called()

    def test_first_chunk_failure_does_not_delete_object(self):
        """
        A failure before a confirmed first-chunk response
        must not trigger cleanup by deterministic file ID.
        """
        client = self.make_client()

        with patch.object(
            client,
            "_upload_chunk",
            side_effect=OSError(
                "Simulated first-chunk failure"
            ),
        ):
            with patch.object(
                client,
                "delete_file",
            ) as mocked_delete:
                with self.assertRaises(OSError):
                    client.upload_stream(
                        file_id=self.FILE_ID,
                        stream=approved_fixture_file(b"test"),
                        size=4,
                        filename="example.txt",
                    )

        mocked_delete.assert_not_called()
