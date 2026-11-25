from tempfile import TemporaryDirectory
from unittest.mock import Mock, PropertyMock, patch

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.test import SimpleTestCase

from profiles.avatar_storage import DeveloperAvatarStorage
from profiles.test_avatar_security import make_avatar
from support.storage import PrivateBugScreenshotStorage
from support.test_screenshot_security import make_screenshot

from security.enforcement import VerifiedUpload
from security.storage_approval import StorageApprovalError
from security.streams import ReadOnlyUploadStream
from security.tests.approved_uploads import make_approved_upload


class ImageStorageBoundaryTests(SimpleTestCase):

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.local = FileSystemStorage(
            location=self.directory.name
        )

        self.avatar = DeveloperAvatarStorage()

        avatar_patch = patch.object(
            DeveloperAvatarStorage,
            "active_storage",
            new_callable=PropertyMock,
            return_value=self.local,
        )

        avatar_patch.start()
        self.addCleanup(avatar_patch.stop)

        self.screenshot = PrivateBugScreenshotStorage(
            location=self.directory.name
        )

    def cases(self):
        return (
            ("avatar", self.avatar, make_avatar),
            ("screenshot", self.screenshot, make_screenshot),
        )

    def test_approved_uploads_saved_exactly(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    name = storage.save(
                        label + ".png",
                        upload,
                    )

                self.assertTrue(storage.exists(name))

                with storage.open(name, "rb") as saved:
                    self.assertEqual(
                        saved.read(),
                        verified.content,
                    )

    def test_unapproved_uploads_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as upload:
                    with self.assertRaises(StorageApprovalError):
                        storage.save(label + ".png", upload)

                self.assertFalse(
                    storage.exists(label + ".png")
                )

    def test_direct_private_save_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as upload:
                    with self.assertRaises(StorageApprovalError):
                        storage._save(label + ".png", upload)

                self.assertFalse(
                    storage.exists(label + ".png")
                )

    def test_content_file_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with ContentFile(b"Unapproved content") as upload:
                    with self.assertRaises(StorageApprovalError):
                        storage.save(label + ".png", upload)

    def test_fabricated_snapshot_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                fabricated = VerifiedUpload(
                    content=verified.content,
                    result=verified.result,
                    name=verified.name,
                    content_type=verified.content_type,
                    charset=verified.charset,
                )

                with fabricated.open_upload() as upload:
                    with self.assertRaises(StorageApprovalError):
                        storage.save(label + ".png", upload)

    def test_modified_content_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    old_stream = upload.file

                    upload.file = ReadOnlyUploadStream(
                        b"x" * verified.size
                    )

                    old_stream.close()

                    with self.assertRaises(StorageApprovalError):
                        storage.save(label + ".png", upload)

    def test_modified_metadata_rejected(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    upload.size += 1

                    with self.assertRaises(StorageApprovalError):
                        storage.save(label + ".png", upload)

    def test_storage_reads_from_beginning(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    upload.seek(5)

                    name = storage.save(
                        label + ".png",
                        upload,
                    )

                with storage.open(name, "rb") as saved:
                    self.assertEqual(
                        saved.read(),
                        verified.content,
                    )

    def test_existing_file_preserved_on_rejection(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    name = storage.save(
                        label + ".png",
                        upload,
                    )

                with factory() as unapproved:
                    with self.assertRaises(StorageApprovalError):
                        storage.save(name, unapproved)

                with storage.open(name, "rb") as saved:
                    self.assertEqual(
                        saved.read(),
                        verified.content,
                    )

    def test_existing_file_deletion_preserved(self):
        for label, storage, factory in self.cases():
            with self.subTest(storage=label):
                with factory() as original:
                    verified = make_approved_upload(original)

                with verified.open_upload() as upload:
                    name = storage.save(
                        label + ".png",
                        upload,
                    )

                storage.delete(name)
                self.assertFalse(storage.exists(name))

    def test_unapproved_avatar_never_reaches_backend(self):
        backend = Mock()

        with patch.object(
            DeveloperAvatarStorage,
            "active_storage",
            new_callable=PropertyMock,
            return_value=backend,
        ):
            with make_avatar() as upload:
                with self.assertRaises(StorageApprovalError):
                    self.avatar._save("avatar.png", upload)

        backend._save.assert_not_called()

    def test_unapproved_screenshot_never_reaches_backend(self):
        backend = Mock()

        with patch.object(
            PrivateBugScreenshotStorage,
            "active_storage",
            new_callable=PropertyMock,
            return_value=backend,
        ):
            with make_screenshot() as upload:
                with self.assertRaises(StorageApprovalError):
                    self.screenshot._save("screenshot.png", upload)

        backend.save.assert_not_called()

    def test_approved_avatar_backend_handoff(self):
        backend = Mock()
        backend._save.return_value = "avatar.png"

        with make_avatar() as original:
            verified = make_approved_upload(original)

        with verified.open_upload() as upload:
            with patch.object(
                DeveloperAvatarStorage,
                "active_storage",
                new_callable=PropertyMock,
                return_value=backend,
            ):
                result = self.avatar._save(
                    "avatar.png",
                    upload,
                )

            self.assertEqual(result, "avatar.png")
            from security.storage_approval import require_storage_approval
            backend._save.assert_called_once()
            args, kwargs = backend._save.call_args
            self.assertEqual(len(args), 2)
            self.assertEqual(kwargs, {})
            self.assertEqual(args[0], 'avatar.png')
            canonical = args[1]
            self.addCleanup(canonical.close)
            self.assertIsNot(canonical, upload)
            self.assertIsNot(canonical.file, upload.file)
            self.assertEqual(
                require_storage_approval(canonical),
                require_storage_approval(upload),
            )
            self.assertEqual(
                canonical.file.getvalue(),
                upload.file.getvalue(),
            )

    def test_approved_screenshot_backend_handoff(self):
        backend = Mock()
        backend.save.return_value = "screenshot.png"

        with make_screenshot() as original:
            verified = make_approved_upload(original)

        with verified.open_upload() as upload:
            with patch.object(
                PrivateBugScreenshotStorage,
                "active_storage",
                new_callable=PropertyMock,
                return_value=backend,
            ):
                result = self.screenshot._save(
                    "screenshot.png",
                    upload,
                )

            self.assertEqual(result, "screenshot.png")
            from security.storage_approval import require_storage_approval
            backend.save.assert_called_once()
            args, kwargs = backend.save.call_args
            self.assertEqual(len(args), 2)
            self.assertEqual(kwargs, {})
            self.assertEqual(args[0], 'screenshot.png')
            canonical = args[1]
            self.addCleanup(canonical.close)
            self.assertIsNot(canonical, upload)
            self.assertIsNot(canonical.file, upload.file)
            self.assertEqual(
                require_storage_approval(canonical),
                require_storage_approval(upload),
            )
            self.assertEqual(
                canonical.file.getvalue(),
                upload.file.getvalue(),
            )
