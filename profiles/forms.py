from django import forms
from django.core.exceptions import ValidationError
from django.core.files.images import get_image_dimensions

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

        # An unchanged avatar is an existing database file.
        if not hasattr(avatar, "content_type"):
            return avatar

        if avatar.size > 5 * 1024 * 1024:
            raise ValidationError("Profile pictures must be 5 MB or smaller.")

        allowed_types = {
            "image/jpeg",
            "image/png",
            "image/webp",
        }

        if avatar.content_type not in allowed_types:
            raise ValidationError("Upload a JPG, PNG or WebP image.")

        from pathlib import Path

        allowed_formats = {
            "JPEG": ({"jpg", "jpeg"}, "image/jpeg"),
            "PNG": ({"png"}, "image/png"),
            "WEBP": ({"webp"}, "image/webp"),
        }

        from PIL import Image, UnidentifiedImageError

        position = avatar.tell()
        try:
            avatar.seek(0)
            with Image.open(avatar) as inspected:
                actual_format = inspected.format
                inspected.verify()
        except (OSError, ValueError, UnidentifiedImageError):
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