"""Immutable, structured results for centralized file scanning."""

from dataclasses import dataclass
from enum import StrEnum
import math
import re


_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


class ScanStatus(StrEnum):
    CLEAN = "CLEAN"
    INFECTED = "INFECTED"
    SUSPICIOUS = "SUSPICIOUS"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class ScanResult:
    status: ScanStatus
    backend: str
    reason_code: str
    sha256: str = ""
    size_bytes: int = 0
    signature: str = ""
    duration_ms: float = 0.0

    def __post_init__(self):
        if not isinstance(self.status, ScanStatus):
            raise TypeError("Invalid scan status.")

        if not isinstance(self.backend, str):
            raise TypeError("Invalid scanner backend.")

        if not self.backend.strip() or len(self.backend) > 64:
            raise ValueError("Invalid scanner backend.")

        if not isinstance(self.reason_code, str):
            raise TypeError("Invalid reason code.")

        if not re.fullmatch(
            r"[A-Z][A-Z0-9_]{0,63}",
            self.reason_code,
        ):
            raise ValueError("Invalid reason code.")

        if not isinstance(self.sha256, str):
            raise TypeError("Invalid SHA-256 fingerprint.")

        if self.sha256 and not _SHA256_PATTERN.fullmatch(
            self.sha256
        ):
            raise ValueError("Invalid SHA-256 fingerprint.")

        if self.status is ScanStatus.CLEAN and not self.sha256:
            raise ValueError(
                "Clean scan results require a SHA-256 fingerprint."
            )

        if type(self.size_bytes) is not int:
            raise TypeError("Invalid file size.")

        if self.size_bytes < 0:
            raise ValueError("File size cannot be negative.")

        if not isinstance(self.signature, str):
            raise TypeError("Invalid scanner signature.")

        if len(self.signature) > 255:
            raise ValueError("Scanner signature is too long.")

        if any(
            ord(character) < 32 or ord(character) == 127
            for character in self.signature
        ):
            raise ValueError("Invalid scanner signature characters.")

        if isinstance(self.duration_ms, bool) or not isinstance(
            self.duration_ms, (int, float)
        ):
            raise TypeError("Invalid scan duration.")

        if (
            not math.isfinite(self.duration_ms)
            or self.duration_ms < 0
        ):
            raise ValueError("Invalid scan duration.")

    @property
    def is_clean(self) -> bool:
        return self.status is ScanStatus.CLEAN

    @property
    def is_blocked(self) -> bool:
        return self.status is not ScanStatus.CLEAN

    @property
    def requires_incident(self) -> bool:
        return self.status in {
            ScanStatus.INFECTED,
            ScanStatus.SUSPICIOUS,
        }

    @property
    def is_operational_error(self) -> bool:
        return self.status is ScanStatus.ERROR
