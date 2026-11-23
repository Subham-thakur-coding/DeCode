from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, RequestFactory
from PIL import Image

from config.security_headers import SecurityHeadersMiddleware
from profiles.forms import DeveloperProfileForm
from support.forms import BugReportForm


def image_upload(fmt="PNG", name="sample.png", mime="image/png"):
    stream = BytesIO()
    Image.new("RGB", (32, 32), "white").save(
        stream,
        format=fmt,
    )
    return SimpleUploadedFile(
        name,
        stream.getvalue(),
        content_type=mime,
    )


class SecurityHardeningTests(SimpleTestCase):
    def test_avatar_valid_png(self):
        form = DeveloperProfileForm()
        form.cleaned_data = {
            "avatar": image_upload(),
        }
        self.assertIsNotNone(form.clean_avatar())

    def test_avatar_mismatched_extension_rejected(self):
        form = DeveloperProfileForm()
        form.cleaned_data = {
            "avatar": image_upload(
                name="sample.jpg",
            ),
        }
        with self.assertRaisesMessage(
            Exception,
            "must match",
        ):
            form.clean_avatar()

    def test_avatar_mismatched_mime_rejected(self):
        form = DeveloperProfileForm()
        form.cleaned_data = {
            "avatar": image_upload(
                mime="image/jpeg",
            ),
        }
        with self.assertRaisesMessage(
            Exception,
            "must match",
        ):
            form.clean_avatar()

    def bug_data(self):
        return {
            "title": "A valid screenshot bug",
            "description": (
                "The expected page does not display correctly."
            ),
            "steps_to_reproduce": "Open the page",
            "expected_behavior": "The page loads",
            "actual_behavior": "The page is empty",
            "severity": "MEDIUM",
        }

    def test_bug_valid_png(self):
        form = BugReportForm(
            data=self.bug_data(),
            files={"screenshot": image_upload()},
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_bug_mismatched_extension_rejected(self):
        form = BugReportForm(
            data=self.bug_data(),
            files={
                "screenshot": image_upload(
                    name="sample.jpg",
                ),
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("screenshot", form.errors)

    def test_bug_mismatched_mime_rejected(self):
        form = BugReportForm(
            data=self.bug_data(),
            files={
                "screenshot": image_upload(
                    mime="image/jpeg",
                ),
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("screenshot", form.errors)

    def test_csp_enforced(self):
        from django.http import HttpResponse

        middleware = SecurityHeadersMiddleware(
            lambda request: HttpResponse("OK")
        )
        response = middleware(
            RequestFactory().get("/")
        )
        self.assertIn(
            "Content-Security-Policy",
            response,
        )
        self.assertNotIn(
            "Content-Security-Policy-Report-Only",
            response,
        )

    def test_existing_enforced_csp_preserved(self):
        from django.http import HttpResponse

        def response(request):
            result = HttpResponse("OK")
            result["Content-Security-Policy"] = (
                "default-src 'none'; sandbox"
            )
            return result

        result = SecurityHeadersMiddleware(response)(
            RequestFactory().get("/")
        )

        self.assertEqual(
            result["Content-Security-Policy"],
            "default-src 'none'; sandbox",
        )
        self.assertNotIn(
            "Content-Security-Policy-Report-Only",
            result,
        )
