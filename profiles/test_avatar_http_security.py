"""HTTP and storage boundary tests for developer avatar security."""

import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import PropertyMock, patch

from django.contrib.auth import get_user_model
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from moderation.models import AccountRestriction
from profiles.avatar_storage import DeveloperAvatarStorage
from profiles.models import DeveloperProfile
from profiles.test_avatar_security import make_verified
from security.enforcement import UploadRejectedError
from security.results import ScanResult, ScanStatus


class AvatarHTTPSecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.user = User.objects.create_user(
            email="avatar-http@example.com",
            password="ControlledTestPassword123!",
        )

        cls.moderator = User.objects.create_user(
            email="avatar-http-moderator@example.com",
            password="ControlledTestPassword123!",
        )

        cls.profile, _ = DeveloperProfile.objects.get_or_create(
            user=cls.user,
        )

        cls.profile.headline = "Original headline"
        cls.profile.avatar = "developer_avatars/existing.png"
        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            cls.profile.save()

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.storage = FileSystemStorage(
            location=self.directory.name,
            base_url="/test-media/",
        )

        self.storage_patcher = patch.object(
            DeveloperAvatarStorage,
            "active_storage",
            new_callable=PropertyMock,
            return_value=self.storage,
        )

        self.storage_patcher.start()
        self.addCleanup(self.storage_patcher.stop)

        self.mode_patcher = patch(
            "profiles.avatar_storage.appwrite_avatar_storage_enabled",
            return_value=False,
        )

        self.mode_patcher.start()
        self.addCleanup(self.mode_patcher.stop)

        self.field_mode_patcher = patch(
            "profiles.avatar_field.appwrite_avatar_storage_enabled",
            return_value=False,
        )

        self.field_mode_patcher.start()
        self.addCleanup(self.field_mode_patcher.stop)

        self.save_patcher = patch.object(
            self.storage,
            "_save",
            wraps=self.storage._save,
        )

        self.storage_save = self.save_patcher.start()
        self.addCleanup(self.save_patcher.stop)

        self.scanner_patcher = patch(
            "profiles.forms.inspect_avatar_upload",
            side_effect=make_verified,
        )

        self.inspect = self.scanner_patcher.start()
        self.addCleanup(self.scanner_patcher.stop)

        self.original_name = self.profile.avatar.name

        self.original_path = Path(
            self.storage.path(self.original_name)
        )

        self.original_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.original_path.write_bytes(
            b"existing-avatar-test-content"
        )

        self.client.force_login(self.user)
        self.url = reverse("profiles:edit")

    def make_image(self):
        with BytesIO() as buffer:
            with Image.new(
                "RGB",
                (32, 32),
                color=(30, 100, 200),
            ) as image:
                image.save(buffer, format="PNG")

            return buffer.getvalue()

    def data(self, **overrides):
        data = {
            "username": self.profile.username,
            "headline": "Updated headline",
            "bio": "",
            "location": "",
            "experience_level": "BEGINNER",
            "available_for_collaboration": "on",
            "github_url": "",
            "linkedin_url": "",
            "portfolio_url": "",
        }

        data.update(overrides)
        return data

    def upload(self, content=None, **overrides):
        if content is None:
            content = self.make_image()

        with SimpleUploadedFile(
            "new-avatar.png",
            content,
            content_type="image/png",
        ) as avatar:
            return self.client.post(
                self.url,
                self.data(
                    avatar=avatar,
                    **overrides,
                ),
            )

    def stored_files(self):
        root = Path(self.directory.name)

        return {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if path.is_file()
        }

    def reject(self, status, reason, signature=""):
        self.inspect.side_effect = UploadRejectedError(
            ScanResult(
                status=status,
                backend="controlled-http-test",
                reason_code=reason,
                signature=signature,
                sha256="96fa31480e1415b772f1bf34de6399836f5a965bc2635496c0d900898a9cf22f" if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else "",
                size_bytes=36 if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else 0,
            )
        )

    def assert_upload_blocked(self, response):
        self.assertEqual(response.status_code, 200)

        self.storage_save.assert_not_called()

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            self.original_name,
        )

        self.assertEqual(
            self.profile.headline,
            "Original headline",
        )

        self.assertEqual(
            self.original_path.read_bytes(),
            b"existing-avatar-test-content",
        )

        self.assertEqual(
            self.stored_files(),
            {self.original_name},
        )

    def test_clean_upload_reaches_storage(self):
        response = self.upload()

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()
        self.storage_save.assert_called_once()

        self.profile.refresh_from_db()

        self.assertNotEqual(
            self.profile.avatar.name,
            self.original_name,
        )

        self.assertTrue(
            self.storage.exists(self.profile.avatar.name)
        )

    def test_stored_bytes_match_verified_content(self):
        content = self.make_image()

        response = self.upload(content)

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        with self.storage.open(
            self.profile.avatar.name,
            "rb",
        ) as stored:
            actual = stored.read()

        self.assertEqual(actual, content)

        self.assertEqual(
            hashlib.sha256(actual).hexdigest(),
            hashlib.sha256(content).hexdigest(),
        )

    def test_scan_occurs_before_storage(self):
        def inspect_before_storage(upload):
            self.storage_save.assert_not_called()
            return make_verified(upload)

        self.inspect.side_effect = inspect_before_storage

        response = self.upload()

        self.assertEqual(response.status_code, 302)
        self.inspect.assert_called_once()
        self.storage_save.assert_called_once()

    def test_original_mutation_cannot_change_stored_bytes(self):
        content = self.make_image()

        def inspect_and_modify(upload):
            verified = make_verified(upload)

            upload.seek(0)
            upload.write(b"modified-original")
            upload.seek(0)

            return verified

        self.inspect.side_effect = inspect_and_modify

        response = self.upload(content)

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        with self.storage.open(
            self.profile.avatar.name,
            "rb",
        ) as stored:
            self.assertEqual(stored.read(), content)

    def test_infected_upload_never_reaches_storage(self):
        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test.Signature",
        )

        response = self.upload()

        self.assert_upload_blocked(response)
        self.inspect.assert_called_once()

        self.assertTrue(
            response.context["form"]
            .avatar_security_result.requires_incident
        )

    def test_suspicious_upload_never_reaches_storage(self):
        self.reject(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            "Controlled.Heuristic",
        )

        response = self.upload()

        self.assert_upload_blocked(response)
        self.inspect.assert_called_once()

        self.assertTrue(
            response.context["form"]
            .avatar_security_result.requires_incident
        )

    def test_scanner_unavailable_never_reaches_storage(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        response = self.upload()

        self.assert_upload_blocked(response)

        self.assertFalse(
            response.context["form"]
            .avatar_security_result.requires_incident
        )

    def test_scanner_timeout_never_reaches_storage(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
        )

        response = self.upload()

        self.assert_upload_blocked(response)

    def test_configuration_failure_never_reaches_storage(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_CONFIGURATION_ERROR",
        )

        response = self.upload()

        self.assert_upload_blocked(response)

    def test_anonymous_upload_never_reaches_scanner(self):
        self.client.logout()

        response = self.upload()

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

        self.inspect.assert_not_called()
        self.storage_save.assert_not_called()

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            self.original_name,
        )

        self.assertEqual(
            self.stored_files(),
            {self.original_name},
        )

    def test_restricted_upload_never_reaches_scanner(self):
        AccountRestriction.objects.create(
            user=self.user,
            restriction_type=(
                AccountRestriction.RestrictionType.PLATFORM
            ),
            reason="Controlled avatar security test.",
            issued_by=self.moderator,
        )

        response = self.upload()

        self.assert_upload_blocked(response)
        self.inspect.assert_not_called()

    def test_invalid_image_never_reaches_scanner(self):
        response = self.upload(
            content=b"not-a-valid-image"
        )

        self.assert_upload_blocked(response)
        self.inspect.assert_not_called()

    def test_invalid_profile_never_reaches_scanner(self):
        response = self.upload(username="")

        self.assert_upload_blocked(response)
        self.inspect.assert_not_called()

    def test_unchanged_avatar_does_not_require_scanner(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        response = self.client.post(
            self.url,
            self.data(),
        )

        self.assertEqual(response.status_code, 302)

        self.inspect.assert_not_called()
        self.storage_save.assert_not_called()

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

        self.assertEqual(
            self.profile.avatar.name,
            self.original_name,
        )

    def test_profile_get_does_not_require_scanner(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.inspect.assert_not_called()
        self.storage_save.assert_not_called()

    def test_rejected_upload_does_not_expose_signature(self):
        signature = "Controlled.Internal.Signature"

        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            signature,
        )

        response = self.upload()

        self.assert_upload_blocked(response)

        self.assertNotContains(
            response,
            signature,
        )