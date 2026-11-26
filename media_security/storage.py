import os
import re
import uuid
import hashlib
import hmac

from dataclasses import dataclass
from urllib.parse import quote

import boto3

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .exceptions import MediaStorageError
from .policy import (
    CHAT,
    COMMUNITY,
    MAX_CHAT_FILE_BYTES,
    MAX_COMMUNITY_FILE_BYTES,
    SIGNED_URL_TTL_SECONDS,
)
from .validators import (
    ValidatedMedia,
    normalize_filename,
)


@dataclass(frozen=True, slots=True)
class StoredMedia:
    scope: str
    key: str
    filename: str
    content_type: str
    size: int
    sha256: str
    is_image: bool


class R2MediaStorage:

    def __init__(self, scope):
        if scope not in (CHAT, COMMUNITY):
            raise MediaStorageError(
                "Invalid media storage scope."
            )

        self.scope = scope

        account = os.environ.get(
            "DECODE_R2_ACCOUNT_ID", ""
        ).strip()

        if not re.fullmatch(
            r"[a-fA-F0-9]{32}", account
        ):
            raise MediaStorageError(
                "R2 account configuration is unavailable."
            )

        prefix = f"DECODE_R2_{scope}"

        self.bucket = os.environ.get(
            f"{prefix}_BUCKET", ""
        ).strip()

        expected_bucket = {
            CHAT: "decode-chat-media",
            COMMUNITY: "decode-community-media",
        }[scope]

        if self.bucket != expected_bucket:
            raise MediaStorageError(
                "Invalid media bucket configuration."
            )

        access_key = os.environ.get(
            f"{prefix}_ACCESS_KEY_ID", ""
        )

        secret_key = os.environ.get(
            f"{prefix}_SECRET_ACCESS_KEY", ""
        )

        if not access_key or not secret_key:
            raise MediaStorageError(
                "R2 credentials are unavailable."
            )

        try:
            self.client = boto3.client(
                "s3",
                endpoint_url=(
                    f"https://{account}"
                    ".r2.cloudflarestorage.com"
                ),
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                region_name="auto",
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=5,
                    read_timeout=20,
                    retries={
                        "max_attempts": 2,
                        "mode": "standard",
                    },
                    s3={
                        "addressing_style": "path",
                    },
                    request_checksum_calculation=(
                        "when_required"
                    ),
                    response_checksum_validation=(
                        "when_required"
                    ),
                ),
            )
        except (BotoCoreError, ClientError) as exc:
            raise MediaStorageError(
                "Media storage is unavailable."
            ) from exc

    def _validate_key(self, key):
        pattern = (
            rf"{self.scope.lower()}/"
            r"[a-f0-9]{32}[.]"
            r"(webp|pdf|txt)"
        )

        if not isinstance(key, str):
            raise MediaStorageError(
                "Invalid media storage key."
            )

        if not re.fullmatch(pattern, key):
            raise MediaStorageError(
                "Invalid media storage key."
            )

        if (
            self.scope == COMMUNITY
            and not key.endswith(".webp")
        ):
            raise MediaStorageError(
                "Invalid community media key."
            )

    def upload(self, media, *, object_key=None):
        if not isinstance(media, ValidatedMedia):
            raise MediaStorageError(
                "Validated media is required."
            )

        limit = (
            MAX_CHAT_FILE_BYTES
            if self.scope == CHAT
            else MAX_COMMUNITY_FILE_BYTES
        )

        allowed = {
            ".webp": ("image/webp", True),
            ".pdf": ("application/pdf", False),
            ".txt": ("text/plain", False),
        }

        if allowed.get(media.extension) != (
            media.content_type,
            media.is_image,
        ):
            raise MediaStorageError(
                "Invalid media metadata."
            )

        if (
            self.scope == COMMUNITY
            and not media.is_image
        ):
            raise MediaStorageError(
                "Community storage accepts images only."
            )

        if (
            media.size != len(media.content)
            or media.size <= 0
            or media.size > limit
        ):
            raise MediaStorageError(
                "Invalid media size."
            )

        actual_hash = hashlib.sha256(
            media.content
        ).hexdigest()

        if not hmac.compare_digest(
            actual_hash,
            media.sha256,
        ):
            raise MediaStorageError(
                "Media integrity verification failed."
            )

        key = object_key or (
            f"{self.scope.lower()}/"
            f"{uuid.uuid4().hex}"
            f"{media.extension}"
        )

        if not key.endswith(media.extension):
            raise MediaStorageError(
                "Storage key extension mismatch."
            )

        self._validate_key(key)

        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=media.content,
                ContentType=media.content_type,
                ContentDisposition="attachment",
                CacheControl="private, no-store",
                Metadata={
                    "sha256": media.sha256,
                },
            )

        except (BotoCoreError, ClientError) as exc:
            raise MediaStorageError(
                "Media upload could not be completed."
            ) from exc

        return StoredMedia(
            scope=self.scope,
            key=key,
            filename=media.filename,
            content_type=media.content_type,
            size=media.size,
            sha256=media.sha256,
            is_image=media.is_image,
        )

    def delete(self, key):
        self._validate_key(key)

        try:
            self.client.delete_object(
                Bucket=self.bucket,
                Key=key,
            )
        except (BotoCoreError, ClientError) as exc:
            raise MediaStorageError(
                "Media deletion could not be completed."
            ) from exc

    def signed_download_url(self, key, filename):
        self._validate_key(key)

        filename = normalize_filename(filename)

        disposition = (
            "attachment; filename*=UTF-8''"
            + quote(filename, safe="")
        )

        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentDisposition": (
                        disposition
                    ),
                    "ResponseContentType": (
                        "application/octet-stream"
                    ),
                    "ResponseCacheControl": (
                        "private, no-store"
                    ),
                },
                ExpiresIn=SIGNED_URL_TTL_SECONDS,
                HttpMethod="GET",
            )
        except (BotoCoreError, ClientError) as exc:
            raise MediaStorageError(
                "Media download is unavailable."
            ) from exc

    def signed_image_url(self, key):
        self._validate_key(key)

        if not key.endswith(".webp"):
            raise MediaStorageError(
                "Only sanitized images support previews."
            )

        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentDisposition": "inline",
                    "ResponseContentType": "image/webp",
                    "ResponseCacheControl": (
                        "private, no-store"
                    ),
                },
                ExpiresIn=SIGNED_URL_TTL_SECONDS,
                HttpMethod="GET",
            )
        except (BotoCoreError, ClientError) as exc:
            raise MediaStorageError(
                "Image preview is unavailable."
            ) from exc


    def confirm_deleted(self, key):
        self._validate_key(key)

        try:
            self.client.head_object(
                Bucket=self.bucket,
                Key=key,
            )

        except ClientError as exc:
            code = str(
                exc.response.get("Error", {}).get("Code")
            )

            if code in ("404", "NoSuchKey", "NotFound"):
                return True

            raise MediaStorageError(
                "Object deletion could not be verified."
            ) from exc

        except BotoCoreError as exc:
            raise MediaStorageError(
                "Object deletion could not be verified."
            ) from exc

        return False
