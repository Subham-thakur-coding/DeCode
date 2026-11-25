
"""
DeCode developer avatar delivery tests.

Verifies:
- Public avatar delivery
- HTTP response headers
- Active account restrictions
- Missing and unsupported avatars
- Local storage failures
- Appwrite API failures
- Safe error responses

No external Appwrite API calls are made.
"""

from contextlib import ExitStack
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import connections
from django.test import TestCase
from django.urls import reverse

from config.appwrite_client import AppwriteAPIError
from profiles.models import DeveloperProfile


User = get_user_model()


class DeveloperAvatarDeliveryTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="avatar-delivery@example.com",
            password="TestPassword123!",
            first_name="Avatar",
        )

        cls.profile = DeveloperProfile.objects.get(
            user=cls.user,
        )

        cls.profile.avatar.name = (
            "developer_avatars/test-avatar.png"
        )

        # Establish a historical pre-security fixture.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            cls.profile.save(
                update_fields=["avatar"],
            )

    def avatar_url(self, username=None):
        return reverse(
            "profiles:avatar_file",
            kwargs={
                "username": username or self.profile.username,
            },
        )

    def close_test_response(self, response):
        """
        Close a streaming response without closing the active
        Django TestCase database transaction.

        HttpResponse.close() emits request_finished, whose
        close_old_connections receiver can close a database
        connection while TestCase is inside an atomic block.

        Temporarily protect initialized database connections
        during response cleanup.

        This helper is test-only and does not disconnect
        Django's global signal receivers.
        """
        with ExitStack() as stack:
            for connection in connections.all(
                initialized_only=True
            ):
                stack.enter_context(
                    patch.object(
                        connection,
                        "close_if_unusable_or_obsolete",
                    )
                )

            response.close()

    def test_anonymous_visitor_can_view_active_avatar(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            return_value=ContentFile(b"test-image-bytes"),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            b"".join(response.streaming_content),
            b"test-image-bytes",
        )

        self.close_test_response(response)

    def test_avatar_content_type_is_correct(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            return_value=ContentFile(b"test-image-bytes"),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(
            response["Content-Type"],
            "image/png",
        )

        self.close_test_response(response)

    def test_avatar_has_security_headers(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            return_value=ContentFile(b"test-image-bytes"),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )

        self.assertEqual(
            response["Content-Disposition"],
            "inline",
        )

        self.assertEqual(
            response["Cache-Control"],
            "public, max-age=300",
        )

        self.close_test_response(response)

    def test_inactive_account_avatar_is_hidden(self):
        self.user.is_active = False
        self.user.save(
            update_fields=["is_active"],
        )

        response = self.client.get(
            self.avatar_url()
        )

        self.assertEqual(response.status_code, 404)

    def test_missing_avatar_returns_404(self):
        self.profile.avatar = None
        self.profile.save(
            update_fields=["avatar"],
        )

        response = self.client.get(
            self.avatar_url()
        )

        self.assertEqual(response.status_code, 404)

    def test_missing_storage_file_returns_404(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=FileNotFoundError,
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 404)

    def test_unsupported_file_type_returns_404(self):
        self.profile.avatar.name = (
            "developer_avatars/unsafe.html"
        )

        # Simulate a historical unsupported avatar reference.
        from unittest.mock import patch as fixture_patch
        with fixture_patch(
            "security.model_guards.require_model_file_approval",
            return_value=None,
        ):
            self.profile.save(
                update_fields=["avatar"],
            )

        response = self.client.get(
            self.avatar_url()
        )

        self.assertEqual(response.status_code, 404)

    def test_unknown_developer_returns_404(self):
        response = self.client.get(
            self.avatar_url(
                username="developer-does-not-exist",
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_storage_os_error_returns_503(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=OSError("Storage unavailable"),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 503)

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.assertEqual(
            response["Retry-After"],
            "60",
        )

        self.assertNotIn(
            b"Storage unavailable",
            response.content,
        )

    def test_appwrite_service_failure_returns_503(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Appwrite service unavailable",
                status_code=503,
            ),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 503)

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )

        self.assertEqual(
            response["Retry-After"],
            "60",
        )

    def test_appwrite_authentication_failure_is_hidden(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=AppwriteAPIError(
                "Invalid Appwrite API key",
                status_code=401,
            ),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 503)

        self.assertNotIn(
            b"Invalid Appwrite API key",
            response.content,
        )

    def test_appwrite_error_does_not_expose_backend_details(self):
        secret_message = (
            "Internal Appwrite storage configuration details"
        )

        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=AppwriteAPIError(
                secret_message,
                status_code=500,
            ),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 503)

        self.assertNotIn(
            secret_message.encode("utf-8"),
            response.content,
        )

        self.assertEqual(
            response["Content-Type"],
            "text/plain; charset=utf-8",
        )

    def test_appwrite_404_is_treated_as_missing_file(self):
        with patch.object(
            self.profile.avatar.storage,
            "open",
            side_effect=FileNotFoundError(
                "Appwrite file not found"
            ),
        ):
            response = self.client.get(
                self.avatar_url()
            )

        self.assertEqual(response.status_code, 404)
