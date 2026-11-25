"""Regression tests for avatar enforcement in profile forms."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from profiles.forms import DeveloperProfileForm
from profiles.models import DeveloperProfile
from profiles.test_avatar_security import (
    make_avatar,
    make_verified,
)
from security.enforcement import UploadRejectedError
from security.results import ScanResult, ScanStatus


class AvatarFormSecurityTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="avatar-security@example.com",
            password="ControlledTestPassword123!",
        )

        self.profile, _ = DeveloperProfile.objects.get_or_create(
            user=self.user,
        )

        self.profile.username = "avatar-security"
        self.profile.avatar = "developer_avatars/existing.png"
        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            self.profile.save()

        self.original_name = self.profile.avatar.name

        self.avatar = make_avatar()
        self.addCleanup(self.avatar.close)

        self.data = {
            "username": self.profile.username,
            "headline": "Developer",
            "bio": "",
            "location": "",
            "experience_level": "BEGINNER",
            "available_for_collaboration": "on",
            "github_url": "",
            "linkedin_url": "",
            "portfolio_url": "",
        }

        self.patcher = patch(
            "profiles.forms.inspect_avatar_upload",
            side_effect=make_verified,
        )

        self.inspect = self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def make_form(self, files=None, data=None):
        return DeveloperProfileForm(
            data=self.data if data is None else data,
            files=files,
            instance=self.profile,
        )

    def reject_with(self, status, reason, signature=""):
        self.inspect.side_effect = UploadRejectedError(
            ScanResult(
                status=status,
                backend="controlled-test",
                reason_code=reason,
                signature=signature,
            )
        )

    def test_clean_avatar_form_accepted(self):
        form = self.make_form({"avatar": self.avatar})

        self.assertTrue(form.is_valid(), form.errors)
        self.inspect.assert_called_once()
        self.assertTrue(form.avatar_security_result.is_clean)

    def test_existing_avatar_not_rescanned(self):
        form = self.make_form()

        self.assertTrue(form.is_valid(), form.errors)
        self.inspect.assert_not_called()

        self.assertEqual(
            form.instance.avatar.name,
            self.original_name,
        )

    def test_unbound_form_not_scanned(self):
        form = DeveloperProfileForm(instance=self.profile)

        self.assertFalse(form.is_valid())
        self.inspect.assert_not_called()

    def test_invalid_form_not_scanned(self):
        data = dict(self.data)
        data["username"] = ""

        form = self.make_form(
            {"avatar": self.avatar},
            data=data,
        )

        self.assertFalse(form.is_valid())
        self.inspect.assert_not_called()

    def test_invalid_image_not_scanned(self):
        with SimpleUploadedFile(
            "invalid.png",
            b"not an image",
            content_type="image/png",
        ) as upload:
            form = self.make_form({"avatar": upload})

            self.assertFalse(form.is_valid())
            self.inspect.assert_not_called()

    def test_infected_avatar_rejected(self):
        self.reject_with(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test.Signature",
        )

        form = self.make_form({"avatar": self.avatar})

        self.assertFalse(form.is_valid())

        self.assertTrue(
            form.has_error(
                "avatar",
                "avatar_security_threat",
            )
        )

        self.assertTrue(
            form.avatar_security_result.requires_incident
        )

    def test_suspicious_avatar_rejected(self):
        self.reject_with(
            ScanStatus.SUSPICIOUS,
            "SUSPICIOUS_CONTENT",
            "Controlled.Heuristic",
        )

        form = self.make_form({"avatar": self.avatar})

        self.assertFalse(form.is_valid())
        self.assertTrue(
            form.avatar_security_result.requires_incident
        )

    def test_unavailable_scanner_rejected(self):
        self.reject_with(
            ScanStatus.ERROR,
            "SCANNER_UNAVAILABLE",
        )

        form = self.make_form({"avatar": self.avatar})

        self.assertFalse(form.is_valid())

        self.assertTrue(
            form.has_error(
                "avatar",
                "avatar_security_unavailable",
            )
        )

        self.assertFalse(
            form.avatar_security_result.requires_incident
        )

    def test_rejected_replacement_preserves_avatar(self):
        self.reject_with(
            ScanStatus.ERROR,
            "SCANNER_TIMEOUT",
        )

        form = self.make_form({"avatar": self.avatar})

        self.assertFalse(form.is_valid())

        self.assertEqual(
            form.instance.avatar.name,
            self.original_name,
        )

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            self.original_name,
        )

    def test_rejected_form_cannot_save(self):
        self.reject_with(
            ScanStatus.INFECTED,
            "MALWARE_DETECTED",
            "Controlled.Test",
        )

        form = self.make_form({"avatar": self.avatar})

        self.assertFalse(form.is_valid())

        with self.assertRaises(ValueError):
            form.save()

    def test_save_commit_false_uses_verified_bytes(self):
        expected = self.avatar.read()
        self.avatar.seek(0)

        form = self.make_form({"avatar": self.avatar})

        self.assertTrue(form.is_valid(), form.errors)

        self.avatar.seek(0)
        self.avatar.write(b"modified")

        instance = form.save(commit=False)

        try:
            instance.avatar.seek(0)

            self.assertEqual(
                instance.avatar.read(),
                expected,
            )
        finally:
            instance.avatar.close()

    def test_repeated_validation_scans_once(self):
        form = self.make_form({"avatar": self.avatar})

        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.is_valid(), form.errors)

        self.inspect.assert_called_once()

    def test_avatar_removal_not_scanned(self):
        data = dict(self.data)
        data["avatar-clear"] = "on"

        form = self.make_form(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        self.inspect.assert_not_called()

        self.assertFalse(form.cleaned_data["avatar"])