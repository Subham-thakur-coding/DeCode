
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image

from .forms import BugReportForm
from .models import BugReport


class BugReportFormTests(SimpleTestCase):

    def valid_data(self):
        return {
            "title": "Chat messages are not loading",
            "description": (
                "The chat page remains empty after "
                "opening an existing conversation."
            ),
            "steps_to_reproduce": (
                "Open Messages and select a conversation."
            ),
            "expected_behavior": (
                "The conversation messages should appear."
            ),
            "actual_behavior": (
                "The conversation remains empty."
            ),
            "severity": BugReport.Severity.MEDIUM,
        }

    def make_image(self, image_format="PNG"):
        buffer = BytesIO()

        image = Image.new(
            "RGB",
            (100, 100),
            color="white",
        )

        image.save(buffer, format=image_format)

        content_types = {
            "PNG": "image/png",
            "JPEG": "image/jpeg",
            "WEBP": "image/webp",
            "GIF": "image/gif",
        }

        extensions = {
            "PNG": "png",
            "JPEG": "jpg",
            "WEBP": "webp",
            "GIF": "gif",
        }

        return SimpleUploadedFile(
            f"screenshot.{extensions[image_format]}",
            buffer.getvalue(),
            content_type=content_types[image_format],
        )

    def test_valid_form_without_screenshot(self):
        form = BugReportForm(data=self.valid_data())

        self.assertTrue(form.is_valid(), form.errors)

    def test_valid_png_screenshot(self):
        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": self.make_image("PNG")},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_valid_jpeg_screenshot(self):
        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": self.make_image("JPEG")},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_valid_webp_screenshot(self):
        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": self.make_image("WEBP")},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_short_title_rejected(self):
        data = self.valid_data()
        data["title"] = "Bug"

        form = BugReportForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("title", form.errors)

    def test_short_description_rejected(self):
        data = self.valid_data()
        data["description"] = "Broken"

        form = BugReportForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("description", form.errors)

    def test_invalid_severity_rejected(self):
        data = self.valid_data()
        data["severity"] = "EXTREME"

        form = BugReportForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("severity", form.errors)

    def test_invalid_text_file_rejected(self):
        screenshot = SimpleUploadedFile(
            "screenshot.png",
            b"This is not a real image.",
            content_type="image/png",
        )

        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": screenshot},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("screenshot", form.errors)

    def test_gif_screenshot_rejected(self):
        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": self.make_image("GIF")},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("screenshot", form.errors)

    def test_oversized_screenshot_rejected(self):
        screenshot = self.make_image("PNG")

        screenshot.size = 5 * 1024 * 1024 + 1

        form = BugReportForm(
            data=self.valid_data(),
            files={"screenshot": screenshot},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("screenshot", form.errors)

    def test_form_does_not_expose_admin_fields(self):
        form = BugReportForm()

        self.assertNotIn("reporter", form.fields)
        self.assertNotIn("tracking_id", form.fields)
        self.assertNotIn("status", form.fields)
        self.assertNotIn("admin_notes", form.fields)
