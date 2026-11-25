"""Administrative avatar upload security regression tests."""

import hashlib
from tempfile import TemporaryDirectory
from unittest.mock import PropertyMock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from profiles.avatar_storage import DeveloperAvatarStorage
from profiles.models import DeveloperProfile, Skill
from profiles.test_avatar_security import make_avatar, make_verified
from security.enforcement import UploadRejectedError
from security.results import ScanResult, ScanStatus


User = get_user_model()


class AdminAvatarSecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.superadmin = User.objects.create_user(
            email="avatar-superadmin@example.com",
            password="ControlledTestPassword123!",
            is_staff=True,
            is_superuser=True,
            is_email_verified=True,
        )

        cls.developer = User.objects.create_user(
            email="avatar-developer@example.com",
            password="ControlledTestPassword123!",
            is_email_verified=True,
        )

        cls.staff = User.objects.create_user(
            email="avatar-staff@example.com",
            password="ControlledTestPassword123!",
            is_staff=True,
            is_email_verified=True,
        )

        cls.profile, _ = DeveloperProfile.objects.get_or_create(
            user=cls.developer,
            defaults={
                "username": "avatar-security-developer",
            },
        )

        cls.profile.headline = "Original headline"
        cls.profile.save(update_fields=["headline"])

        cls.skill = Skill.objects.create(
            name="Controlled Security Test Skill",
        )

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.storage = FileSystemStorage(
            location=directory.name,
            base_url="/isolated-test-media/",
        )

        self.start_patch(
            patch.object(
                DeveloperAvatarStorage,
                "active_storage",
                new_callable=PropertyMock,
                return_value=self.storage,
            )
        )

        self.start_patch(
            patch(
                "profiles.avatar_storage.appwrite_avatar_storage_enabled",
                return_value=False,
            )
        )

        self.start_patch(
            patch(
                "profiles.avatar_field.appwrite_avatar_storage_enabled",
                return_value=False,
            )
        )

        old_upload = make_avatar()
        old_upload.seek(0)
        self.old_content = old_upload.read()
        old_upload.seek(0)

        self.old_name = self.storage.save(
            "developer_avatars/existing.png",
            old_upload,
        )

        self.profile.avatar = self.old_name
        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            self.profile.save(update_fields=["avatar"])

        self.storage_save = self.start_patch(
            patch.object(
                self.storage,
                "_save",
                wraps=self.storage._save,
            )
        )

        self.scanner = self.start_patch(
            patch(
                "profiles.forms.inspect_avatar_upload",
                side_effect=make_verified,
            )
        )

        self.client.force_login(self.superadmin)

        self.url = reverse(
            "admin:profiles_developerprofile_change",
            args=[self.profile.pk],
        )

    def start_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def payload(self):
        return {
            "user": self.developer.pk,
            "username": self.profile.username,
            "headline": "Updated admin headline",
            "bio": "",
            "location": "",
            "experience_level": "BEGINNER",
            "available_for_collaboration": "on",
            "skills": [self.skill.pk],
            "github_url": "",
            "linkedin_url": "",
            "portfolio_url": "",
            "_save": "Save",
        }

    def submit(self, upload=None):
        data = self.payload()

        if upload is not None:
            data["avatar"] = upload

        return self.client.post(self.url, data)

    def assert_saved(self, response):
        if response.status_code == 200:
            form = response.context["adminform"].form
            self.fail(
                "Admin form rejected unexpectedly: "
                + str(form.errors.as_json())
            )

        self.assertEqual(response.status_code, 302)

    def assert_preserved(self):
        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            self.old_name,
        )

        self.assertEqual(
            self.profile.headline,
            "Original headline",
        )

        self.storage_save.assert_not_called()

        with self.storage.open(self.old_name, "rb") as handle:
            self.assertEqual(
                handle.read(),
                self.old_content,
            )

    def reject(self, status, reason, signature=""):
        self.scanner.side_effect = UploadRejectedError(
            ScanResult(
                status=status,
                backend="controlled-admin-test",
                reason_code=reason,
                signature=signature,
                sha256="96fa31480e1415b772f1bf34de6399836f5a965bc2635496c0d900898a9cf22f" if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else "",
                size_bytes=36 if status in (ScanStatus.INFECTED, ScanStatus.SUSPICIOUS) else 0,
            )
        )

    def assert_rejected(self, response):
        self.assertEqual(response.status_code, 200)

        form = response.context["adminform"].form

        self.assertIn("avatar", form.errors)
        self.scanner.assert_called_once()
        self.assert_preserved()

        return form

    def test_superadmin_clean_avatar_upload(self):
        response = self.submit(make_avatar())

        self.assert_saved(response)
        self.scanner.assert_called_once()
        self.storage_save.assert_called_once()

        self.profile.refresh_from_db()

        self.assertNotEqual(
            self.profile.avatar.name,
            self.old_name,
        )

        self.assertTrue(
            self.storage.exists(self.profile.avatar.name)
        )

    def test_clean_avatar_exact_byte_integrity(self):
        upload = make_avatar()

        upload.seek(0)
        expected = upload.read()
        upload.seek(0)

        response = self.submit(upload)
        self.assert_saved(response)

        self.profile.refresh_from_db()

        with self.storage.open(
            self.profile.avatar.name, "rb"
        ) as handle:
            stored = handle.read()

        self.assertEqual(stored, expected)

        self.assertEqual(
            hashlib.sha256(stored).hexdigest(),
            hashlib.sha256(expected).hexdigest(),
        )

    def test_scanner_runs_before_storage(self):
        def inspect(upload):
            self.storage_save.assert_not_called()
            return make_verified(upload)

        self.scanner.side_effect = inspect

        self.assert_saved(
            self.submit(make_avatar())
        )

        self.storage_save.assert_called_once()

    def test_infected_avatar_rejected_for_superadmin(self):
        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Admin.Test.Signature",
        )

        response = self.submit(make_avatar())
        form = self.assert_rejected(response)

        self.assertTrue(
            form.avatar_security_result.requires_incident
        )

        self.assertNotContains(
            response,
            "Controlled.Admin.Test.Signature",
        )

    def test_suspicious_avatar_rejected_for_superadmin(self):
        self.reject(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
        )

        form = self.assert_rejected(
            self.submit(make_avatar())
        )

        self.assertTrue(
            form.avatar_security_result.requires_incident
        )

    def test_scanner_unavailable_fails_closed(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        form = self.assert_rejected(
            self.submit(make_avatar())
        )

        self.assertFalse(
            form.avatar_security_result.requires_incident
        )

    def test_scanner_timeout_fails_closed(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
        )

        self.assert_rejected(
            self.submit(make_avatar())
        )

    def test_scanner_configuration_error_fails_closed(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_CONFIGURATION_ERROR",
        )

        self.assert_rejected(
            self.submit(make_avatar())
        )

    def test_scanner_protocol_error_fails_closed(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_PROTOCOL_ERROR",
        )

        self.assert_rejected(
            self.submit(make_avatar())
        )

    def test_unchanged_avatar_does_not_require_scan(self):
        self.reject(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        response = self.submit()
        self.assert_saved(response)

        self.scanner.assert_not_called()
        self.storage_save.assert_not_called()

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            self.old_name,
        )

        self.assertEqual(
            self.profile.headline,
            "Updated admin headline",
        )

    def test_skills_selection_is_preserved(self):
        self.assert_saved(self.submit())

        self.assertTrue(
            self.profile.skills.filter(
                pk=self.skill.pk,
            ).exists()
        )

        self.scanner.assert_not_called()

    def test_invalid_image_rejected_before_scanning(self):
        upload = SimpleUploadedFile(
            "invalid.png",
            b"Not an image.",
            content_type="image/png",
        )

        response = self.submit(upload)

        self.assertEqual(response.status_code, 200)

        form = response.context["adminform"].form

        self.assertIn("avatar", form.errors)
        self.scanner.assert_not_called()
        self.assert_preserved()

    def test_invalid_profile_rejected_before_scanning(self):
        data = self.payload()
        data["username"] = "invalid username!"
        data["avatar"] = make_avatar()

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)

        form = response.context["adminform"].form

        self.assertIn("username", form.errors)
        self.scanner.assert_not_called()
        self.assert_preserved()

    def test_ordinary_user_cannot_upload_through_admin(self):
        self.client.force_login(self.developer)

        response = self.submit(make_avatar())

        self.assertEqual(response.status_code, 302)
        self.scanner.assert_not_called()
        self.assert_preserved()

    def test_anonymous_user_cannot_upload_through_admin(self):
        self.client.logout()

        response = self.submit(make_avatar())

        self.assertEqual(response.status_code, 302)
        self.scanner.assert_not_called()
        self.assert_preserved()

    def test_staff_without_permission_cannot_upload(self):
        self.client.force_login(self.staff)

        response = self.submit(make_avatar())

        self.assertEqual(response.status_code, 403)
        self.scanner.assert_not_called()
        self.assert_preserved()

    def test_authorized_staff_cannot_bypass_scanner(self):
        permission = Permission.objects.get(
            content_type__app_label="profiles",
            codename="change_developerprofile",
        )

        self.staff.user_permissions.add(permission)
        self.client.force_login(self.staff)

        self.reject(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Staff.Test",
        )

        self.assert_rejected(
            self.submit(make_avatar())
        )

    def test_admin_get_does_not_trigger_scan(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.scanner.assert_not_called()
        self.storage_save.assert_not_called()

    def test_original_upload_mutation_does_not_change_snapshot(self):
        verified_content = []

        def inspect(upload):
            verified = make_verified(upload)
            verified_content.append(verified.content)

            upload.seek(0)
            upload.write(b"Modified request content.")
            upload.seek(0)

            return verified

        self.scanner.side_effect = inspect

        self.assert_saved(
            self.submit(make_avatar())
        )

        self.profile.refresh_from_db()

        with self.storage.open(
            self.profile.avatar.name, "rb"
        ) as handle:
            self.assertEqual(
                handle.read(),
                verified_content[0],
            )
