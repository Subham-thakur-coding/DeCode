"""Public client interface for NetVibe Control."""

from dataclasses import dataclass
from typing import Any

from .transport import (
    ControlConfigurationError,
    ControlHTTPError,
    ControlProtocolError,
    ControlResponse,
    ControlSDKError,
    ControlTransport,
    ControlTransportError,
)


@dataclass(frozen=True, repr=False)
class ControlClientConfig:
    """Immutable connection configuration.

    The token is intentionally excluded from repr.
    """

    base_url: str
    token: str
    timeout: float = 5.0
    retries: int = 2
    retry_delay: float = 0.25
    allow_http_localhost: bool = False

    def __repr__(self) -> str:
        return (
            "ControlClientConfig("
            f"base_url={self.base_url!r}, "
            "token='[REDACTED]', "
            f"timeout={self.timeout!r}, "
            f"retries={self.retries!r}, "
            f"retry_delay={self.retry_delay!r}, "
            f"allow_http_localhost={self.allow_http_localhost!r}"
            ")"
        )


@dataclass(frozen=True)
class ControlResult:
    """Result of a non-raising, fail-safe request."""

    ok: bool
    data: Any = None
    status_code: int | None = None
    error: str | None = None


class ControlClient:
    """Reusable SDK client for NetVibe applications.

    Strict methods raise typed SDK exceptions.
    Safe methods return a ControlResult instead.
    """

    def __init__(self, config: ControlClientConfig):
        if not isinstance(config, ControlClientConfig):
            raise ControlConfigurationError(
                "A ControlClientConfig instance is required."
            )

        self._transport = ControlTransport(
            base_url=config.base_url,
            token=config.token,
            timeout=config.timeout,
            retries=config.retries,
            retry_delay=config.retry_delay,
            allow_http_localhost=config.allow_http_localhost,
        )

    def __repr__(self) -> str:
        return (
            "ControlClient("
            f"base_url={self._transport.base_url!r}, "
            "token='[REDACTED]')"
        )

    def get(self, path: str) -> ControlResponse:
        """Perform an authenticated GET request."""
        return self._transport.request("GET", path)

    def post(
        self,
        path: str,
        payload: Any,
    ) -> ControlResponse:
        """Perform an authenticated JSON POST request."""
        return self._transport.request(
            "POST",
            path,
            payload=payload,
        )

    def safe_get(self, path: str) -> ControlResult:
        """GET without propagating SDK communication failures."""
        return self._safe_request("GET", path)

    def safe_post(
        self,
        path: str,
        payload: Any,
    ) -> ControlResult:
        """POST without propagating SDK communication failures."""
        return self._safe_request(
            "POST",
            path,
            payload=payload,
        )

    def _safe_request(
        self,
        method: str,
        path: str,
        *,
        payload: Any = None,
    ) -> ControlResult:
        try:
            response = self._transport.request(
                method,
                path,
                payload=payload,
            )
        except ControlHTTPError as exc:
            return ControlResult(
                ok=False,
                status_code=exc.status_code,
                error="http_error",
            )
        except ControlConfigurationError:
            raise
        except ControlProtocolError:
            return ControlResult(
                ok=False,
                error="protocol_error",
            )
        except ControlTransportError:
            return ControlResult(
                ok=False,
                error="transport_error",
            )

        return ControlResult(
            ok=True,
            data=response.data,
            status_code=response.status_code,
        )


__all__ = [
    "ControlClient",
    "ControlClientConfig",
    "ControlResult",
]