
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.images import get_image_dimensions

from .models import BugReport, ContactRequest


# ==========================================================
# CONTACT REQUEST FORM
# ==========================================================


class ContactRequestForm(forms.ModelForm):
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "tabindex": "-1",
                "autocomplete": "off",
                "aria-hidden": "true",
            }
        ),
    )

    class Meta:
        model = ContactRequest

        fields = (
            "name",
            "email",
            "subject",
            "category",
            "message",
        )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()

        if len(name) < 2:
            raise ValidationError(
                "Name must contain at least 2 characters."
            )

        return name

    def clean_subject(self):
        subject = self.cleaned_data["subject"].strip()

        if len(subject) < 5:
            raise ValidationError(
                "Subject must contain at least 5 characters."
            )

        return subject

    def clean_message(self):
        message = self.cleaned_data["message"].strip()

        if len(message) < 20:
            raise ValidationError(
                "Message must contain at least 20 characters."
            )

        return message

    def clean_website(self):
        website = self.cleaned_data.get("website", "")

        if website:
            raise ValidationError(
                "Invalid submission."
            )

        return website


# ==========================================================
# BUG REPORT FORM CONFIGURATION
# ==========================================================


MAX_BUG_SCREENSHOT_SIZE = 5 * 1024 * 1024

ALLOWED_BUG_SCREENSHOT_FORMATS = {
    "JPEG",
    "PNG",
    "WEBP",
}

MAX_BUG_SCREENSHOT_PIXELS = 20_000_000


# ==========================================================
# BUG REPORT FORM
# ==========================================================


class BugReportForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        uploaded_files = kwargs.get("files")
        if uploaded_files is None and len(args) >= 2:
            uploaded_files = args[1]

        original_upload = (
            uploaded_files.get("screenshot")
            if uploaded_files is not None
            else None
        )

        self._original_screenshot_content_type = getattr(
            original_upload, "content_type", None
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = BugReport

        fields = (
            "title",
            "description",
            "steps_to_reproduce",
            "expected_behavior",
            "actual_behavior",
            "severity",
            "screenshot",
        )

        widgets = {
            "title": forms.TextInput(
                attrs={
                    "placeholder": "Briefly describe the problem",
                    "maxlength": 200,
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 5,
                    "placeholder": "Explain what went wrong",
                }
            ),
            "steps_to_reproduce": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "How can we reproduce this issue?",
                }
            ),
            "expected_behavior": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "What should have happened?",
                }
            ),
            "actual_behavior": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "What happened instead?",
                }
            ),
            "screenshot": forms.ClearableFileInput(
                attrs={
                    "accept": "image/jpeg,image/png,image/webp",
                }
            ),
        }

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if len(title) < 5:
            raise ValidationError(
                "Bug title must contain at least 5 characters."
            )

        return title

    def clean_description(self):
        description = self.cleaned_data["description"].strip()

        if len(description) < 20:
            raise ValidationError(
                "Bug description must contain at least 20 characters."
            )

        return description

    def clean_screenshot(self):
        screenshot = self.cleaned_data.get("screenshot")

        if not screenshot:
            return screenshot

        if screenshot.size > MAX_BUG_SCREENSHOT_SIZE:
            raise ValidationError(
                "Screenshot must be 5 MB or smaller."
            )

        image = getattr(screenshot, "image", None)

        if image is None:
            raise ValidationError(
                "Please upload a valid image."
            )

        if image.format not in ALLOWED_BUG_SCREENSHOT_FORMATS:
            raise ValidationError(
                "Only JPEG, PNG, and WebP screenshots are allowed."
            )

        from pathlib import Path

        expected_formats = {
            "JPEG": ({"jpg", "jpeg"}, "image/jpeg"),
            "PNG": ({"png"}, "image/png"),
            "WEBP": ({"webp"}, "image/webp"),
        }

        expected_extensions, expected_mime = expected_formats[
            image.format
        ]

        actual_extension = (
            Path(screenshot.name).suffix.lower().lstrip(".")
        )

        if (
            actual_extension not in expected_extensions
            or self._original_screenshot_content_type != expected_mime
        ):
            raise ValidationError(
                "Screenshot extension, content type and format must match."
            )

        try:
            width, height = get_image_dimensions(screenshot)

            if not width or not height:
                raise ValidationError(
                    "Unable to read screenshot dimensions."
                )

            if width * height > MAX_BUG_SCREENSHOT_PIXELS:
                raise ValidationError(
                    "Screenshot dimensions are too large."
                )

        except (OSError, ValueError):
            raise ValidationError(
                "The screenshot is invalid or corrupted."
            )

        return screenshot
