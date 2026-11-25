"""Validated environment-based upload security configuration."""

import os
import re

from collections.abc import Mapping
from dataclasses import dataclass, field

from security.backends.base import ScannerLimits
from security.backends.remote import RemoteScannerBackend
from security.exceptions import ScannerConfigurationError


_INTEGER_PATTERN = re.compile(r"[0-9]+")
_NUMBER_PATTERN = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _read_text(environment, key, default):
    value = environment.get(key, default)

    if not isinstance(value, str):
        raise ScannerConfigurationError(
            f"Invalid configuration value: {key}."
        )

    value = value.strip()

    if not value:
        raise ScannerConfigurationError(
            f"Empty configuration value: {key}."
        )

    return value


def _read_integer(environment, key, default):
    value = _read_text(environment, key, str(default))

    if len(value) > 12 or not _INTEGER_PATTERN.fullmatch(value):
        raise ScannerConfigurationError(
            f"Invalid integer configuration: {key}."
        )

    return int(value)


def _read_number(environment, key, default):
    value = _read_text(environment, key, str(default))

    if len(value) > 24 or not _NUMBER_PATTERN.fullmatch(value):
        raise ScannerConfigurationError(
            f"Invalid numeric configuration: {key}."
        )

    return float(value)


@dataclass(frozen=True, slots=True)
class ScannerConfiguration:
    """Immutable configuration for supported scanner transports."""

    mode: str = "development"
    provider: str = "clamav"
    host: str = "127.0.0.1"
    port: int = 3310

    limits: ScannerLimits = field(
        default_factory=ScannerLimits
    )

    endpoint: str = ""
    token: str = field(default="", repr=False)

    def __post_init__(self):
        if self.mode not in (
            "development",
            "production",
        ):
            raise ScannerConfigurationError(
                "Unsupported scanner operating mode."
            )

        if not isinstance(self.limits, ScannerLimits):
            raise ScannerConfigurationError(
                "Invalid scanner resource limits."
            )

        if self.host != "127.0.0.1":
            raise ScannerConfigurationError(
                "Raw scanner connections must use loopback."
            )

        if type(self.port) is not int:
            raise ScannerConfigurationError(
                "Scanner port must be an integer."
            )

        if not 1 <= self.port <= 65535:
            raise ScannerConfigurationError(
                "Scanner port is outside the permitted range."
            )

        if self.mode == "development":
            if self.provider != "clamav":
                raise ScannerConfigurationError(
                    "Unsupported development scanner provider."
                )

            if self.endpoint != "" or self.token != "":
                raise ScannerConfigurationError(
                    "Remote credentials are prohibited "
                    "in local development mode."
                )

            return

        if self.provider != "remote-clamav":
            raise ScannerConfigurationError(
                "Production requires the secure remote scanner."
            )

        if self.port != 3310:
            raise ScannerConfigurationError(
                "Raw scanner ports are not configurable "
                "in production mode."
            )

        # Validate the remote transport configuration.
        # Construction does not perform a network request.
        RemoteScannerBackend(
            endpoint=self.endpoint,
            token=self.token,
            limits=self.limits,
        )

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
    ):
        """Load explicit configuration without insecure fallbacks."""

        if environment is None:
            environment = os.environ

        if not isinstance(environment, Mapping):
            raise ScannerConfigurationError(
                "Invalid scanner environment."
            )

        try:
            mode = _read_text(
                environment,
                "UPLOAD_SECURITY_MODE",
                "",
            ).lower()

            provider = _read_text(
                environment,
                "UPLOAD_SECURITY_PROVIDER",
                "clamav",
            ).lower()

            host = _read_text(
                environment,
                "UPLOAD_SECURITY_HOST",
                "127.0.0.1",
            )

            port = _read_integer(
                environment,
                "UPLOAD_SECURITY_PORT",
                3310,
            )

            limits = ScannerLimits(
                max_file_bytes=_read_integer(
                    environment,
                    "UPLOAD_SECURITY_MAX_FILE_BYTES",
                    10 * 1024 * 1024,
                ),
                chunk_bytes=_read_integer(
                    environment,
                    "UPLOAD_SECURITY_CHUNK_BYTES",
                    64 * 1024,
                ),
                connect_timeout=_read_number(
                    environment,
                    "UPLOAD_SECURITY_CONNECT_TIMEOUT",
                    3.0,
                ),
                scan_timeout=_read_number(
                    environment,
                    "UPLOAD_SECURITY_SCAN_TIMEOUT",
                    40.0,
                ),
            )

            endpoint = environment.get(
                "UPLOAD_SECURITY_REMOTE_URL",
                "",
            )

            token = environment.get(
                "UPLOAD_SECURITY_REMOTE_TOKEN",
                "",
            )

            return cls(
                mode=mode,
                provider=provider,
                host=host,
                port=port,
                limits=limits,
                endpoint=endpoint,
                token=token,
            )

        except ScannerConfigurationError:
            raise

        except (TypeError, ValueError, OverflowError) as exc:
            raise ScannerConfigurationError(
                "Invalid scanner configuration."
            ) from exc
