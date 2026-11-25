
"""Authenticated HTTPS malware scanner transport for DeCode."""

import hashlib
import hmac
import json
import re
import secrets
import time
import threading

from urllib.parse import urlsplit

import requests

from security.backends.base import (
    BaseScannerBackend,
    ScannerHealth,
    ScannerVerdict,
)
from security.exceptions import (
    ScannerConfigurationError,
    ScannerProtocolError,
    ScannerTimeoutError,
    ScannerUnavailableError,
    UploadInspectionError,
    UploadLimitExceededError,
    UploadSecurityError,
)
from security.results import ScanStatus


class RemoteScannerBackend(BaseScannerBackend):
    """Communicate with an authenticated remote ClamAV service."""

    MAX_RESPONSE_BYTES = 8192
    PROTOCOL_VERSION = 1

    # Shared across backend instances in this process.
    MAX_ACTIVE_REQUESTS = 2

    _request_slots = threading.BoundedSemaphore(
        MAX_ACTIVE_REQUESTS
    )

    def __init__(
        self,
        limits=None,
        *,
        endpoint,
        token,
    ):
        super().__init__(limits)

        if not isinstance(endpoint, str):
            raise ScannerConfigurationError(
                "Invalid remote scanner endpoint."
            )

        try:
            parsed = urlsplit(endpoint)
            port = parsed.port
        except ValueError as exc:
            raise ScannerConfigurationError(
                "Invalid remote scanner endpoint."
            ) from exc

        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
            or port not in (None, 443)
            or any(
                ord(char) <= 32 or ord(char) == 127
                for char in endpoint
            )
        ):
            raise ScannerConfigurationError(
                "Remote scanner requires a valid HTTPS origin."
            )

        if (
            not isinstance(token, str)
            or not re.fullmatch(
                r"[A-Za-z0-9_-]{43,256}",
                token,
            )
        ):
            raise ScannerConfigurationError(
                "Invalid remote scanner authentication token."
            )

        self._endpoint = endpoint.rstrip("/")
        self._token = token

    @property
    def name(self):
        return "remote-clamav"

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise ScannerTimeoutError(
                "Remote scanner deadline exceeded."
            )

        return remaining

    @staticmethod
    def _unique_json_object(pairs):
        result = {}

        for key, value in pairs:
            if key in result:
                raise ScannerProtocolError(
                    "Duplicate scanner response field."
                )

            result[key] = value

        return result

    def _request(
        self,
        method,
        path,
        *,
        payload=None,
        extra_headers=None,
        deadline,
    ):
        # Never create an unbounded queue of network workers.
        self._remaining(deadline)

        slots = self._request_slots

        if not slots.acquire(blocking=False):
            raise ScannerUnavailableError(
                "Remote scanner request capacity exhausted."
            )

        completed = threading.Event()
        cancelled = threading.Event()
        outcome = {}

        def execute():
            try:
                if cancelled.is_set():
                    return

                self._remaining(deadline)

                result = self._perform_request(
                    method,
                    path,
                    payload=payload,
                    extra_headers=extra_headers,
                    deadline=deadline,
                )

                if not cancelled.is_set():
                    outcome["result"] = result

            except Exception as exc:
                if not cancelled.is_set():
                    outcome["error"] = exc

            finally:
                slots.release()
                completed.set()

        try:
            worker = threading.Thread(
                target=execute,
                name="decode-remote-scanner",
                daemon=True,
            )

            worker.start()

        except BaseException:
            slots.release()
            raise

        try:
            if not completed.wait(
                self._remaining(deadline)
            ):
                raise ScannerTimeoutError(
                    "Remote scanner deadline exceeded."
                )

            # Never accept a result delivered after expiry.
            self._remaining(deadline)

            if "error" in outcome:
                raise outcome["error"]

            if "result" not in outcome:
                raise ScannerUnavailableError(
                    "Remote scanner worker terminated."
                )

            return outcome["result"]

        finally:
            cancelled.set()

    def _perform_request(
        self,
        method,
        path,
        *,
        payload=None,
        extra_headers=None,
        deadline,
    ):
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Cache-Control": "no-store",
        }

        if extra_headers:
            headers.update(extra_headers)

        remaining = self._remaining(deadline)

        try:
            with requests.Session() as session:
                session.trust_env = False

                with session.request(
                    method=method,
                    url=f"{self._endpoint}{path}",
                    headers=headers,
                    data=payload,
                    timeout=(
                        min(
                            self.limits.connect_timeout,
                            remaining,
                        ),
                        remaining,
                    ),
                    verify=True,
                    allow_redirects=False,
                    stream=True,
                ) as response:

                    self._remaining(deadline)

                    if response.status_code != 200:
                        raise ScannerUnavailableError(
                            "Remote scanner rejected the request."
                        )

                    content_type = response.headers.get(
                        "Content-Type",
                        "",
                    ).split(";", 1)[0].strip().lower()

                    if content_type != "application/json":
                        raise ScannerProtocolError(
                            "Invalid scanner response type."
                        )

                    encoding = response.headers.get(
                        "Content-Encoding",
                        "identity",
                    ).lower()

                    if encoding != "identity":
                        raise ScannerProtocolError(
                            "Unsupported response encoding."
                        )

                    body = bytearray()

                    for chunk in response.iter_content(
                        chunk_size=1024
                    ):
                        self._remaining(deadline)

                        body.extend(chunk)

                        if len(body) > self.MAX_RESPONSE_BYTES:
                            raise ScannerProtocolError(
                                "Scanner response is too large."
                            )

                    self._remaining(deadline)

                    try:
                        result = json.loads(
                            body.decode("utf-8"),
                            object_pairs_hook=(
                                self._unique_json_object
                            ),
                        )
                    except (
                        UnicodeError,
                        ValueError,
                        RecursionError,
                    ) as exc:
                        raise ScannerProtocolError(
                            "Invalid scanner JSON response."
                        ) from exc

                    if not isinstance(result, dict):
                        raise ScannerProtocolError(
                            "Invalid scanner response structure."
                        )

                    self._remaining(deadline)

                    return result

        except requests.exceptions.Timeout as exc:
            raise ScannerTimeoutError(
                "Remote scanner request timed out."
            ) from exc

        except requests.exceptions.RequestException as exc:
            raise ScannerUnavailableError(
                "Remote scanner connection failed."
            ) from exc

    def _read_payload(self, stream, deadline):
        payload = bytearray()

        while True:
            self._remaining(deadline)

            read_size = min(
                self.limits.chunk_bytes,
                self.limits.max_file_bytes
                - len(payload) + 1,
            )

            try:
                chunk = stream.read(read_size)
            except Exception as exc:
                raise UploadInspectionError(
                    "Unable to read upload stream."
                ) from exc

            if not isinstance(chunk, bytes):
                raise UploadInspectionError(
                    "Upload stream must contain binary data."
                )

            if len(chunk) > read_size:
                raise UploadInspectionError(
                    "Invalid upload stream read size."
                )

            if not chunk:
                break

            payload.extend(chunk)

            if len(payload) > self.limits.max_file_bytes:
                raise UploadLimitExceededError(
                    "Upload exceeded scanner size limit."
                )

        if not payload:
            raise UploadInspectionError(
                "Empty uploads cannot be scanned."
            )

        return bytes(payload)

    def _validate_protocol(self, result, request_id):
        if (
            type(result.get("protocol_version")) is not int
            or result["protocol_version"]
            != self.PROTOCOL_VERSION
        ):
            raise ScannerProtocolError(
                "Unsupported scanner protocol version."
            )

        returned_id = result.get("request_id")

        if (
            not isinstance(returned_id, str)
            or not returned_id.isascii()
            or not hmac.compare_digest(
                returned_id,
                request_id,
            )
        ):
            raise ScannerProtocolError(
                "Scanner request identifier mismatch."
            )

    def scan(self, stream):
        deadline = (
            time.monotonic()
            + self.limits.scan_timeout
        )

        payload = self._read_payload(
            stream,
            deadline,
        )

        fingerprint = hashlib.sha256(
            payload
        ).hexdigest()

        request_id = secrets.token_hex(16)

        result = self._request(
            "POST",
            "/v1/scan",
            payload=payload,
            extra_headers={
                "Content-Type": "application/octet-stream",
                "X-Request-ID": request_id,
                "X-Content-SHA256": fingerprint,
            },
            deadline=deadline,
        )

        self._validate_protocol(
            result,
            request_id,
        )

        expected_fields = {
            "protocol_version",
            "request_id",
            "status",
            "reason_code",
            "signature",
            "sha256",
            "size_bytes",
        }

        if set(result) != expected_fields:
            raise ScannerProtocolError(
                "Unexpected scanner verdict fields."
            )

        returned_hash = result["sha256"]

        if (
            not isinstance(returned_hash, str)
            or not re.fullmatch(
                r"[0-9a-f]{64}",
                returned_hash,
            )
            or not hmac.compare_digest(
                returned_hash,
                fingerprint,
            )
        ):
            raise ScannerProtocolError(
                "Scanner file fingerprint mismatch."
            )

        if (
            type(result["size_bytes"]) is not int
            or result["size_bytes"] != len(payload)
        ):
            raise ScannerProtocolError(
                "Scanner file size mismatch."
            )

        try:
            verdict = ScannerVerdict(
                status=ScanStatus(result["status"]),
                reason_code=result["reason_code"],
                signature=result["signature"],
            )
        except (TypeError, ValueError) as exc:
            raise ScannerProtocolError(
                "Invalid remote scanner verdict."
            ) from exc

        if (
            verdict.status is ScanStatus.CLEAN
            and verdict.reason_code != "SCAN_CLEAN"
        ):
            raise ScannerProtocolError(
                "Inconsistent clean scanner verdict."
            )

        self._remaining(deadline)

        return verdict

    def healthcheck(self):
        deadline = (
            time.monotonic()
            + self.limits.scan_timeout
        )

        request_id = secrets.token_hex(16)

        try:
            result = self._request(
                "GET",
                "/v1/health",
                extra_headers={
                    "X-Request-ID": request_id,
                },
                deadline=deadline,
            )

            self._validate_protocol(
                result,
                request_id,
            )

            expected_fields = {
                "protocol_version",
                "request_id",
                "available",
                "reason_code",
                "version",
            }

            if set(result) != expected_fields:
                raise ScannerProtocolError(
                    "Invalid scanner health response."
                )

            health = ScannerHealth(
                available=result["available"],
                reason_code=result["reason_code"],
                version=result["version"],
            )

            if health.available and (
                health.reason_code != "SCANNER_READY"
                or not health.version.startswith("ClamAV ")
            ):
                raise ScannerProtocolError(
                    "Inconsistent scanner readiness response."
                )

            self._remaining(deadline)

            return health

        except ScannerTimeoutError:
            return ScannerHealth(
                False,
                "SCANNER_TIMEOUT",
            )

        except (
            UploadSecurityError,
            TypeError,
            ValueError,
        ):
            return ScannerHealth(
                False,
                "SCANNER_UNAVAILABLE",
            )
