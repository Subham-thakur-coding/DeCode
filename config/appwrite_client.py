
"""
DeCode Appwrite Cloud API client.

Provides authenticated, server-side access to Appwrite Storage.

API credentials must never be exposed to browsers.
"""

import os
from urllib.parse import quote, urlparse

import requests

from django.core.exceptions import ImproperlyConfigured


class AppwriteAPIError(Exception):
    """Raised when an Appwrite API operation fails."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class AppwriteClient:
    """
    Appwrite REST API client for DeCode private storage.
    """

    DEFAULT_TIMEOUT = 30
    MAX_SINGLE_UPLOAD = 5 * 1024 * 1024

    def __init__(
        self,
        *,
        endpoint=None,
        project_id=None,
        api_key=None,
        bucket_id=None,
        timeout=DEFAULT_TIMEOUT,
    ):
        self.endpoint = (
            endpoint
            if endpoint is not None
            else os.getenv("APPWRITE_ENDPOINT", "")
        ).strip().rstrip("/")

        self.project_id = (
            project_id
            if project_id is not None
            else os.getenv("APPWRITE_PROJECT_ID", "")
        ).strip()

        self.api_key = (
            api_key
            if api_key is not None
            else os.getenv("APPWRITE_API_KEY", "")
        ).strip()

        self.bucket_id = (
            bucket_id
            if bucket_id is not None
            else os.getenv("APPWRITE_PRIVATE_BUCKET_ID", "")
        ).strip()

        if not all((
            self.endpoint,
            self.project_id,
            self.api_key,
            self.bucket_id,
        )):
            raise ImproperlyConfigured(
                "Appwrite storage requires APPWRITE_ENDPOINT, "
                "APPWRITE_PROJECT_ID, APPWRITE_API_KEY, "
                "and APPWRITE_PRIVATE_BUCKET_ID."
            )

        parsed = urlparse(self.endpoint)

        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or not parsed.path.rstrip("/").endswith("/v1")
        ):
            raise ImproperlyConfigured(
                "APPWRITE_ENDPOINT must be a valid HTTPS "
                "Appwrite API endpoint ending in /v1."
            )

        try:
            self.timeout = float(timeout)
        except (TypeError, ValueError) as exc:
            raise ImproperlyConfigured(
                "Appwrite timeout must be numeric."
            ) from exc

        if not 0 < self.timeout <= 120:
            raise ImproperlyConfigured(
                "Appwrite timeout must be between "
                "0 and 120 seconds."
            )

    def _headers(self):
        return {
            "X-Appwrite-Project": self.project_id,
            "X-Appwrite-Key": self.api_key,
            "Accept": "application/json",
        }

    def _request(self, method, path, **kwargs):
        url = f"{self.endpoint}/{path.lstrip('/')}"

        headers = self._headers()
        headers.update(kwargs.pop("headers", {}))

        try:
            response = requests.request(
                method=method,
                url=url,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=False,
                **kwargs,
            )

            response.raise_for_status()
            return response

        except requests.exceptions.HTTPError as exc:
            status = (
                exc.response.status_code
                if exc.response is not None
                else None
            )

            if exc.response is not None:
                exc.response.close()

            raise AppwriteAPIError(
                f"Appwrite API request failed "
                f"with HTTP status {status}.",
                status_code=status,
            ) from exc

        except requests.exceptions.RequestException as exc:
            raise AppwriteAPIError(
                "Unable to communicate with Appwrite Cloud."
            ) from exc

    def _bucket_path(self):
        return (
            "storage/buckets/"
            f"{quote(self.bucket_id, safe='')}"
        )

    def _file_path(self, file_id):
        if not file_id:
            raise ValueError("Appwrite file ID is required.")

        return (
            f"{self._bucket_path()}/files/"
            f"{quote(str(file_id), safe='')}"
        )

    @staticmethod
    def _json_response(response):
        try:
            return response.json()
        except ValueError as exc:
            raise AppwriteAPIError(
                "Appwrite returned invalid JSON."
            ) from exc
        finally:
            response.close()

    def get_bucket(self):
        response = self._request(
            "GET",
            self._bucket_path(),
        )
        return self._json_response(response)

    def verify_private_bucket(self):
        bucket = self.get_bucket()

        checks = {
            "bucket_enabled": bucket.get("enabled") is True,
            "file_security_enabled": (
                bucket.get("fileSecurity") is True
            ),
            "encryption_enabled": (
                bucket.get("encryption") is True
            ),
            "no_bucket_permissions": (
                not bool(bucket.get("$permissions"))
            ),
        }

        return {
            "bucket_name": bucket.get("name"),
            "maximum_file_size": bucket.get(
                "maximumFileSize"
            ),
            "checks": checks,
            "passed": all(checks.values()),
        }

    def get_file(self, file_id):
        """
        Retrieve metadata for one stored file.
        """
        response = self._request(
            "GET",
            self._file_path(file_id),
        )
        return self._json_response(response)

    def file_exists(self, file_id):
        """
        Return False only for a confirmed HTTP 404.
        """
        try:
            self.get_file(file_id)
            return True
        except AppwriteAPIError as exc:
            if exc.status_code == 404:
                return False
            raise

    def download_file(self, file_id):
        """
        Download a file into memory.

        The caller is responsible for enforcing application
        authorization before calling this method.
        """
        response = self._request(
            "GET",
            f"{self._file_path(file_id)}/download",
        )

        try:
            return response.content
        finally:
            response.close()

    def upload_file(
        self,
        file_id,
        file_content,
        filename,
        content_type="application/octet-stream",
    ):
        """
        Upload a file using Appwrite's multipart REST API.

        This method supports files up to 5 MiB.
        Larger files require Appwrite's chunked upload API,
        which will be implemented separately.
        """
        if not isinstance(file_content, bytes):
            raise TypeError(
                "file_content must be bytes."
            )

        if not file_content:
            raise ValueError(
                "Empty files are not supported."
            )

        if len(file_content) > self.MAX_SINGLE_UPLOAD:
            raise ValueError(
                "File exceeds the single-request upload limit."
            )

        response = self._request(
            "POST",
            f"{self._bucket_path()}/files",
            data={
                "fileId": file_id,
            },
            files={
                "file": (
                    filename,
                    file_content,
                    content_type,
                ),
            },
        )

        return self._json_response(response)

    def delete_file(self, file_id):
        """
        Permanently delete a file from Appwrite.

        Call only after application-level authorization.
        """
        response = self._request(
            "DELETE",
            self._file_path(file_id),
        )

        try:
            return response.status_code in (200, 204)
        finally:
            response.close()
