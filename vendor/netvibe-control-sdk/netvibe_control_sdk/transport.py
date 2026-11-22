"""Secure, dependency-free HTTP transport for NetVibe Control."""

import ipaddress
import json
import math
import re
import socket
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPHandler,
    HTTPSHandler,
    HTTPRedirectHandler,
    Request,
    build_opener,
)


MAX_RESPONSE_BYTES = 1024 * 1024
RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
SAFE_PATH = re.compile(r"^/[A-Za-z0-9/_-]*$")
TOKEN_PATTERN = re.compile(
    r"^nvc_[0-9a-f]{8}-[0-9a-f]{4}-"
    r"[0-9a-f]{4}-[0-9a-f]{4}-"
    r"[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$"
)
DNS_LABEL = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
)


class ControlSDKError(Exception):
    """Base SDK exception with sanitized messages."""


class ControlConfigurationError(ControlSDKError):
    """Invalid SDK configuration or request parameters."""


class ControlTransportError(ControlSDKError):
    """Network communication failure."""


class ControlProtocolError(ControlSDKError):
    """Invalid or oversized server response."""


class ControlHTTPError(ControlSDKError):
    """Non-successful HTTP response."""

    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__(
            f"NetVibe Control returned HTTP {status_code}."
        )


@dataclass(frozen=True)
class ControlResponse:
    """Validated response returned by the Control API."""

    status_code: int
    data: object


class _NoRedirects(HTTPRedirectHandler):
    """Prevent authorization headers reaching redirect targets."""

    def redirect_request(
        self, request, fp, code, msg, headers, url
    ):
        return None


def _valid_hostname(hostname):
    """Accept well-formed DNS names and IP addresses."""

    if not hostname:
        return False

    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        pass

    if len(hostname) > 253 or not hostname.isascii():
        return False

    return all(
        DNS_LABEL.fullmatch(label) is not None
        for label in hostname.split(".")
    )


def _validate_origin(base_url, allow_http_localhost):
    """Validate an explicit HTTP(S) origin without normalization."""

    if not isinstance(base_url, str) or not base_url:
        raise ControlConfigurationError(
            "Control base URL must be a nonempty string."
        )

    if (
        base_url != base_url.strip()
        or any(ord(char) < 33 or ord(char) == 127 for char in base_url)
        or "\\" in base_url
        or "%" in base_url
    ):
        raise ControlConfigurationError(
            "Control base URL contains unsafe characters."
        )

    try:
        parsed = urlsplit(base_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ControlConfigurationError(
            "Control base URL is malformed."
        ) from None

    if (
        not _valid_hostname(hostname)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or not parsed.netloc
        or "@" in parsed.netloc
    ):
        raise ControlConfigurationError(
            "Control base URL must be a valid origin."
        )

    if parsed.scheme not in ("https", "http"):
        raise ControlConfigurationError(
            "Unsupported Control URL scheme."
        )

    local_http = (
        allow_http_localhost is True
        and parsed.scheme == "http"
        and hostname in ("localhost", "127.0.0.1", "::1")
    )

    if parsed.scheme != "https" and not local_http:
        raise ControlConfigurationError(
            "HTTPS is required for Control connections."
        )

    if port is not None and not 1 <= port <= 65535:
        raise ControlConfigurationError(
            "Invalid Control server port."
        )

    # Reject malformed authorities rather than relying on
    # urllib's permissive URL normalization.
    authority = parsed.netloc
    if authority.startswith("["):
        closing = authority.find("]")
        if closing < 0:
            raise ControlConfigurationError(
                "Invalid IPv6 URL authority."
            )

        try:
            ipaddress.IPv6Address(authority[1:closing])
        except ValueError:
            raise ControlConfigurationError(
                "Invalid IPv6 URL authority."
            ) from None

        suffix = authority[closing + 1:]
        if suffix and not re.fullmatch(r":[0-9]+", suffix):
            raise ControlConfigurationError(
                "Invalid URL authority."
            )
    else:
        if authority.count(":") > 1:
            raise ControlConfigurationError(
                "IPv6 addresses must use brackets."
            )

        host_part, separator, port_part = authority.partition(":")
        if host_part.lower() != hostname.lower():
            raise ControlConfigurationError(
                "Invalid URL authority."
            )

        if separator and not re.fullmatch(r"[0-9]+", port_part):
            raise ControlConfigurationError(
                "Invalid URL port."
            )

    return base_url.rstrip("/")


class ControlTransport:
    """Authenticated JSON transport with bounded GET retries."""

    def __init__(
        self,
        *,
        base_url,
        token,
        timeout=5.0,
        retries=2,
        retry_delay=0.25,
        allow_http_localhost=False,
    ):
        validated_url = _validate_origin(
            base_url,
            allow_http_localhost,
        )

        if (
            not isinstance(token, str)
            or TOKEN_PATTERN.fullmatch(token) is None
        ):
            raise ControlConfigurationError(
                "A valid Control API token is required."
            )

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0 < timeout <= 60
        ):
            raise ControlConfigurationError(
                "Timeout must be finite and between 0 and 60 seconds."
            )

        if type(retries) is not int or not 0 <= retries <= 5:
            raise ControlConfigurationError(
                "Retries must be an integer from 0 to 5."
            )

        if (
            isinstance(retry_delay, bool)
            or not isinstance(retry_delay, (int, float))
            or not math.isfinite(retry_delay)
            or not 0 <= retry_delay <= 5
        ):
            raise ControlConfigurationError(
                "Retry delay must be finite and between 0 and 5 seconds."
            )

        self.base_url = validated_url
        self._token = token
        self.timeout = float(timeout)
        self.retries = retries
        self.retry_delay = float(retry_delay)

        self._opener = build_opener(
            HTTPHandler(),
            HTTPSHandler(),
            _NoRedirects(),
        )

    def __repr__(self):
        return (
            f"ControlTransport(base_url={self.base_url!r}, "
            "token='[REDACTED]')"
        )

    def request(self, method, path, *, payload=None):
        """Send an authenticated JSON request to a safe API path."""

        if method not in ("GET", "POST"):
            raise ControlConfigurationError(
                "Only GET and POST are supported."
            )

        if (
            not isinstance(path, str)
            or SAFE_PATH.fullmatch(path) is None
            or path.startswith("//")
            or "//" in path
            or any(
                segment in (".", "..")
                for segment in path.split("/")
            )
        ):
            raise ControlConfigurationError(
                "API path must be a safe absolute path."
            )

        if method == "GET" and payload is not None:
            raise ControlConfigurationError(
                "GET requests cannot include a payload."
            )

        if method == "POST" and payload is None:
            raise ControlConfigurationError(
                "POST requests require a JSON payload."
            )

        encoded = None

        if payload is not None:
            try:
                encoded = json.dumps(
                    payload,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            except (TypeError, ValueError):
                raise ControlConfigurationError(
                    "Request payload must be valid JSON."
                ) from None

            if len(encoded) > MAX_RESPONSE_BYTES:
                raise ControlConfigurationError(
                    "Request payload exceeds the size limit."
                )

        attempts = self.retries + 1 if method == "GET" else 1

        for attempt in range(attempts):
            request = Request(
                url=f"{self.base_url}{path}",
                data=encoded,
                method=method,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": "NetVibe-Control-SDK/0.1.0",
                },
            )

            try:
                with self._opener.open(
                    request,
                    timeout=self.timeout,
                ) as response:
                    return ControlResponse(
                        status_code=response.status,
                        data=self._decode(response),
                    )

            except HTTPError as exc:
                status = exc.code
                exc.close()

                if (
                    method == "GET"
                    and status in RETRYABLE_STATUSES
                    and attempt < attempts - 1
                ):
                    self._sleep(attempt)
                    continue

                raise ControlHTTPError(status) from None

            except (URLError, TimeoutError, socket.timeout, OSError):
                if method == "GET" and attempt < attempts - 1:
                    self._sleep(attempt)
                    continue

                raise ControlTransportError(
                    "Unable to communicate with NetVibe Control."
                ) from None

        raise ControlTransportError(
            "NetVibe Control request attempts exhausted."
        )

    @staticmethod
    def _decode(response):
        """Decode bounded JSON without leaking server response data."""

        raw = response.read(MAX_RESPONSE_BYTES + 1)

        if len(raw) > MAX_RESPONSE_BYTES:
            raise ControlProtocolError(
                "Control response exceeds the size limit."
            )

        if not raw:
            return None

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        if not (
            content_type == "application/json"
            or content_type.startswith("application/json;")
        ):
            raise ControlProtocolError(
                "Control response must use application/json."
            )

        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ControlProtocolError(
                "Control response contains invalid JSON."
            ) from None

    def _sleep(self, attempt):
        if self.retry_delay:
            time.sleep(
                min(self.retry_delay * (2 ** attempt), 5.0)
            )