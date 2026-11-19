
"""
DeCode Appwrite Cloud API client.

Authenticated, server-side Appwrite Storage REST operations.

Features:
- Private bucket verification
- File metadata and existence checks
- Single-request uploads
- Chunked uploads for files larger than 5 MiB
- File downloads
- File deletion
- Validation and safe error reporting

Never expose the Appwrite API key to the browser.
"""

import io
import os
import re
from urllib.parse import quote, urlparse

import requests

from django.core.exceptions import ImproperlyConfigured


class AppwriteAPIError(Exception):
    """An Appwrite request failed."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class AppwriteClient:
    """Server-side Appwrite Storage REST client."""

    DEFAULT_TIMEOUT = 30
    CHUNK_SIZE = 5 * 1024 * 1024

    # Retain the original constant for compatibility.
    MAX_SINGLE_UPLOAD = CHUNK_SIZE

    # DeCode's current largest application upload is 10 MiB.
    # This is deliberately smaller than the verified bucket limit.
    MAX_UPLOAD_SIZE = 10 * 1024 * 1024

    FILE_ID_PATTERN = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9._-]{0,35}$"
    )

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
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
            or parsed.query
            or parsed.fragment
            or parsed.params
            or parsed.path.rstrip("/") != "/v1"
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

    @classmethod
    def validate_file_id(cls, file_id):
        """
        Validate Appwrite's file ID requirements.

        IDs:
        - Must contain 1 to 36 characters.
        - Must begin with a letter or number.
        - May contain letters, numbers, dots, dashes,
          and underscores.
        """
        if (
            not isinstance(file_id, str)
            or not cls.FILE_ID_PATTERN.fullmatch(file_id)
        ):
            raise ValueError(
                "Invalid Appwrite file ID. Use 1-36 characters, "
                "starting with a letter or number, followed by "
                "letters, numbers, dots, dashes or underscores."
            )

        return file_id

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
            response = exc.response

            status = (
                response.status_code
                if response is not None
                else None
            )

            if response is not None:
                response.close()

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
        file_id = self.validate_file_id(file_id)

        return (
            f"{self._bucket_path()}/files/"
            f"{quote(file_id, safe='')}"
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
        """Retrieve configured bucket metadata."""
        response = self._request(
            "GET",
            self._bucket_path(),
        )
        return self._json_response(response)

    def verify_private_bucket(self):
        """Verify essential bucket security settings."""
        bucket = self.get_bucket()

        checks = {
            "bucket_enabled": (
                bucket.get("enabled") is True
            ),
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
        """Retrieve file metadata."""
        response = self._request(
            "GET",
            self._file_path(file_id),
        )
        return self._json_response(response)

    def file_exists(self, file_id):
        """Return False only for a confirmed 404."""
        try:
            self.get_file(file_id)
            return True

        except AppwriteAPIError as exc:
            if exc.status_code == 404:
                return False
            raise

    def download_file(self, file_id):
        """
        Download a file as bytes.

        Application-level authorization must happen before
        this method is called.
        """
        response = self._request(
            "GET",
            f"{self._file_path(file_id)}/download",
        )

        try:
            return response.content
        finally:
            response.close()

    def _upload_chunk(
        self,
        *,
        file_id,
        filename,
        chunk,
        content_type,
        start,
        total_size,
        upload_id=None,
    ):
        """
        Upload one chunk.

        Appwrite uses Content-Range to identify the chunk.
        Subsequent chunks use X-Appwrite-ID to identify the
        upload created by the first request.
        """
        end = start + len(chunk) - 1

        headers = {
            "Content-Range": (
                f"bytes {start}-{end}/{total_size}"
            ),
        }

        if upload_id:
            headers["X-Appwrite-ID"] = upload_id

        response = self._request(
            "POST",
            f"{self._bucket_path()}/files",
            headers=headers,
            data={
                "fileId": file_id,
            },
            files={
                "file": (
                    filename,
                    chunk,
                    content_type,
                ),
            },
        )

        return self._json_response(response)

    def upload_file(
        self,
        file_id,
        file_content,
        filename,
        content_type="application/octet-stream",
    ):
        """
        Upload a file using the appropriate Appwrite protocol.

        Files up to 5 MiB use a single multipart request.
        Larger files use consecutive 5 MiB chunks.

        This method accepts bytes and delegates to
        upload_stream for consistent handling.
        """
        if not isinstance(file_content, bytes):
            raise TypeError(
                "file_content must be bytes."
            )

        return self.upload_stream(
            file_id=file_id,
            stream=io.BytesIO(file_content),
            size=len(file_content),
            filename=filename,
            content_type=content_type,
        )

    def upload_stream(
        self,
        *,
        file_id,
        stream,
        size,
        filename,
        content_type="application/octet-stream",
    ):
        """
        Upload a binary stream.

        The caller supplies its exact size. The stream is read
        in chunks, avoiding a second full-file copy.

        Uploads are sequential, as required by Appwrite.

        If a later chunk fails, this method attempts to delete
        the partial upload. Cleanup failures are not silently
        ignored: they are chained to the original exception.
        """
        file_id = self.validate_file_id(file_id)

        if not isinstance(size, int) or isinstance(size, bool):
            raise TypeError(
                "File size must be an integer."
            )

        if size <= 0:
            raise ValueError(
                "Empty files are not supported."
            )

        if size > self.MAX_UPLOAD_SIZE:
            raise ValueError(
                "File exceeds DeCode's 10 MiB upload limit."
            )

        if not isinstance(filename, str) or not filename:
            raise ValueError(
                "A filename is required."
            )

        if (
            not hasattr(stream, "read")
            or not callable(stream.read)
        ):
            raise TypeError(
                "stream must provide a read() method."
            )

        uploaded = 0
        upload_id = None
        result = None
        first_chunk_completed = False

        try:
            while uploaded < size:
                required = min(
                    self.CHUNK_SIZE,
                    size - uploaded,
                )

                chunk = stream.read(required)

                if not isinstance(chunk, bytes):
                    raise TypeError(
                        "Upload stream must return bytes."
                    )

                if len(chunk) != required:
                    raise ValueError(
                        "Upload stream ended before "
                        "the declared file size."
                    )

                result = self._upload_chunk(
                    file_id=file_id,
                    filename=filename,
                    chunk=chunk,
                    content_type=content_type,
                    start=uploaded,
                    total_size=size,
                    upload_id=upload_id,
                )

                first_chunk_completed = True

                returned_id = result.get("$id")

                if returned_id != file_id:
                    raise AppwriteAPIError(
                        "Appwrite returned an unexpected "
                        "file identifier."
                    )

                upload_id = returned_id
                uploaded += len(chunk)

            return result

        except Exception as upload_error:
            if first_chunk_completed:
                try:
                    self.delete_file(file_id)
                except AppwriteAPIError as cleanup_error:
                    if cleanup_error.status_code != 404:
                        raise AppwriteAPIError(
                            "Upload failed and partial-file "
                            "cleanup also failed."
                        ) from cleanup_error

            raise upload_error

    def delete_file(self, file_id):
        """Permanently delete a stored file."""
        response = self._request(
            "DELETE",
            self._file_path(file_id),
        )

        try:
            return response.status_code in (200, 204)
        finally:
            response.close()
