"""Provider-independent contracts for upload malware scanning."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import math
import re
from typing import BinaryIO

from security.results import ScanStatus


MAX_SUPPORTED_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_CHUNK_BYTES = 64 * 1024
MAX_CHUNK_BYTES = 1024 * 1024

_REASON_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def _validate_reason_code(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("Reason code must be a string.")

    if not _REASON_PATTERN.fullmatch(value):
        raise ValueError("Invalid scanner reason code.")


def _validate_positive_number(
    name: str,
    value: float,
    maximum: float,
) -> None:
    if isinstance(value, bool) or not isinstance(
        value, (int, float)
    ):
        raise TypeError(f"{name} must be numeric.")

    if not math.isfinite(value) or not 0 < value <= maximum:
        raise ValueError(f"Invalid {name}.")


def _validate_signature(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("Signature must be a string.")

    if len(value) > 255:
        raise ValueError("Scanner signature is too long.")

    if any(
        ord(character) < 32 or ord(character) == 127
        for character in value
    ):
        raise ValueError("Invalid scanner signature characters.")


@dataclass(frozen=True, slots=True)
class ScannerLimits:
    """Bounded resource limits for individual scan requests."""

    max_file_bytes: int = MAX_SUPPORTED_FILE_BYTES
    chunk_bytes: int = DEFAULT_CHUNK_BYTES
    connect_timeout: float = 3.0
    scan_timeout: float = 40.0

    def __post_init__(self):
        if type(self.max_file_bytes) is not int:
            raise TypeError("Maximum file size must be an integer.")

        if not 0 < self.max_file_bytes <= MAX_SUPPORTED_FILE_BYTES:
            raise ValueError("Invalid maximum file size.")

        if type(self.chunk_bytes) is not int:
            raise TypeError("Chunk size must be an integer.")

        if not 0 < self.chunk_bytes <= MAX_CHUNK_BYTES:
            raise ValueError("Invalid chunk size.")

        _validate_positive_number(
            "connection timeout",
            self.connect_timeout,
            30.0,
        )

        _validate_positive_number(
            "scan timeout",
            self.scan_timeout,
            120.0,
        )

        if self.connect_timeout > self.scan_timeout:
            raise ValueError(
                "Connection timeout cannot exceed scan timeout."
            )


@dataclass(frozen=True, slots=True)
class ScannerVerdict:
    """Raw detection verdict returned by a scanner provider."""

    status: ScanStatus
    reason_code: str
    signature: str = ""

    def __post_init__(self):
        if not isinstance(self.status, ScanStatus):
            raise TypeError("Invalid scanner verdict status.")

        _validate_reason_code(self.reason_code)
        _validate_signature(self.signature)

        if self.status is ScanStatus.INFECTED and not self.signature:
            raise ValueError(
                "Infected verdicts require a detection signature."
            )

        if self.status is ScanStatus.CLEAN and self.signature:
            raise ValueError(
                "Clean verdicts cannot contain detection signatures."
            )

    @property
    def is_clean(self) -> bool:
        return self.status is ScanStatus.CLEAN

    @property
    def is_blocked(self) -> bool:
        return self.status is not ScanStatus.CLEAN


@dataclass(frozen=True, slots=True)
class ScannerHealth:
    """Structured scanner connectivity and readiness result."""

    available: bool
    reason_code: str
    version: str = ""

    def __post_init__(self):
        if type(self.available) is not bool:
            raise TypeError("Availability must be a boolean.")

        _validate_reason_code(self.reason_code)

        if not isinstance(self.version, str):
            raise TypeError("Scanner version must be a string.")

        if len(self.version) > 255:
            raise ValueError("Scanner version is too long.")

        if any(
            ord(character) < 32 or ord(character) == 127
            for character in self.version
        ):
            raise ValueError("Invalid scanner version characters.")


class BaseScannerBackend(ABC):
    """Common interface implemented by every scanning provider.

    Implementations must inspect the complete supplied byte stream
    before returning a clean verdict.

    Partial scans, timeouts, connection failures, unsupported content
    and ambiguous responses must never produce a clean verdict.

    Backends must enforce configured resource limits and must not
    close, persist or take ownership of the supplied file stream.

    The centralized scanning service owns file positioning,
    fingerprinting, result normalization and upload policy.
    """

    def __init__(self, limits: ScannerLimits | None = None):
        if limits is None:
            limits = ScannerLimits()

        if not isinstance(limits, ScannerLimits):
            raise TypeError("Invalid scanner limits.")

        self._limits = limits

    @property
    def limits(self) -> ScannerLimits:
        return self._limits

    @property
    @abstractmethod
    def name(self) -> str:
        """Return a stable scanner provider identifier."""
        raise NotImplementedError

    @abstractmethod
    def scan(self, stream: BinaryIO) -> ScannerVerdict:
        """Inspect a bounded binary stream and return its verdict."""
        raise NotImplementedError

    @abstractmethod
    def healthcheck(self) -> ScannerHealth:
        """Check scanner connectivity and operational readiness."""
        raise NotImplementedError
