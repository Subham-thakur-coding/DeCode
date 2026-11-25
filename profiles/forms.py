from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.images import get_image_dimensions
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, UnidentifiedImageError

from security.enforcement import UploadRejectedError

from .avatar_security import inspect_avatar_upload
from .models import DeveloperProfile, Skill


class DeveloperProfileForm(forms.ModelForm):
    skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.all(),
        required=False,
        widget=forms.SelectMultiple,
    )

    class Meta:
        model = DeveloperProfile
        fields = [
            "username",
            "headline",
            "bio",
            "location",
            "avatar",
            "experience_level",
            "available_for_collaboration",
            "skills",
            "github_url",
            "linkedin_url",
            "portfolio_url",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.avatar_security_result = None
        self._verified_avatar = None
        self._original_avatar_name = self.instance.avatar.name

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lower()

        if not username:
            raise ValidationError("Please choose a username.")

        if DeveloperProfile.objects.filter(
            username__iexact=username
        ).exclude(pk=self.instance.pk).exists():
            raise ValidationError("This username is already taken.")

        return username

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")

        if not avatar:
            return avatar

        # Preserve unchanged database-backed avatars.
        if not hasattr(avatar, "content_type"):
            return avatar

        if avatar.size > 5 * 1024 * 1024:
            raise ValidationError(
                "Profile pictures must be 5 MB or smaller."
            )

        allowed_types = {
            "image/jpeg",
            "image/png",
            "image/webp",
        }

        if avatar.content_type not in allowed_types:
            raise ValidationError(
                "Upload a JPG, PNG or WebP image."
            )

        allowed_formats = {
            "JPEG": ({"jpg", "jpeg"}, "image/jpeg"),
            "PNG": ({"png"}, "image/png"),
            "WEBP": ({"webp"}, "image/webp"),
        }

        position = avatar.tell()

        try:
            avatar.seek(0)

            with Image.open(avatar) as inspected:
                actual_format = inspected.format
                inspected.verify()

        except (
            OSError,
            ValueError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
        ):
            raise ValidationError("Invalid image file.")

        finally:
            avatar.seek(position)

        expected = allowed_formats.get(actual_format)

        if (
            expected is None
            or Path(avatar.name).suffix.lower().lstrip(".")
            not in expected[0]
            or avatar.content_type != expected[1]
        ):
            raise ValidationError(
                "Image extension, content type and format must match."
            )

        try:
            width, height = get_image_dimensions(avatar)

            if not width or not height:
                raise ValidationError("Invalid image file.")

            if width > 5000 or height > 5000:
                raise ValidationError(
                    "Image dimensions cannot exceed 5000 × 5000 pixels."
                )

        except (OSError, ValueError):
            raise ValidationError("Invalid image file.")

        return avatar

    def full_clean(self):
        """Run normal validation before inspecting new uploads."""

        self.avatar_security_result = None
        self._verified_avatar = None

        super().full_clean()

        if not self.is_bound or self._errors:
            return

        avatar = self.cleaned_data.get("avatar")

        if not isinstance(avatar, UploadedFile):
            return

        try:
            verified = inspect_avatar_upload(avatar)

        except UploadRejectedError as exc:
            self.avatar_security_result = exc.result

            # Restore the original database-backed avatar.
            self.instance.avatar = self._original_avatar_name

            if exc.requires_incident:
                message = (
                    "Your profile picture was blocked because "
                    "a security threat was detected. "
                    "Please choose another image."
                )
                code = "avatar_security_threat"
            else:
                message = (
                    "Your profile picture could not be verified "
                    "securely. Please try again or choose "
                    "another image."
                )
                code = "avatar_security_unavailable"

            self.add_error(
                "avatar",
                ValidationError(message, code=code),
            )

            return

        self.avatar_security_result = verified.result
        self._verified_avatar = verified

        approved = verified.create_upload()

        self.cleaned_data["avatar"] = approved
        self.instance.avatar = approved

    def save(self, commit=True):
        """Use the approved snapshot for new avatar persistence."""

        if self.errors:
            return super().save(commit=commit)

        if self._verified_avatar is not None:
            verified = self._verified_avatar

            approved = verified.create_upload()

            self.cleaned_data["avatar"] = approved
            self.instance.avatar = approved

        return super().save(commit=commit)