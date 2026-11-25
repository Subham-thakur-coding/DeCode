"""Bounded local ClamD streaming backend for DeCode."""

from datetime import datetime, timedelta, timezone
import re
import socket
import struct
import time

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


class ClamAVBackend(BaseScannerBackend):
    """Scan complete binary streams through a local ClamD daemon.

    ClamD's native TCP protocol is not authenticated or encrypted.
    This backend therefore permits loopback connections only.
    Remote production transport must be implemented separately.
    """

    MAX_RESPONSE_BYTES = 4096

    MAX_SIGNATURE_AGE = timedelta(hours=48)
    MAX_FUTURE_SKEW = timedelta(minutes=5)

    VERSION_PATTERN = re.compile(
        r"ClamAV [0-9]+(?:\.[0-9]+){1,3}"
        r"(?:[-+][A-Za-z0-9.]+)?/"
        r"([1-9][0-9]*)/"
        r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) "
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
        r" *([0-9]{1,2}) "
        r"([0-9]{2}):([0-9]{2}):([0-9]{2}) "
        r"([0-9]{4})"
    )

    MONTHS = {
        name: number
        for number, name in enumerate(
            (
                "Jan", "Feb", "Mar", "Apr",
                "May", "Jun", "Jul", "Aug",
                "Sep", "Oct", "Nov", "Dec",
            ),
            start=1,
        )
    }

    WEEKDAYS = (
        "Mon", "Tue", "Wed", "Thu",
        "Fri", "Sat", "Sun",
    )

    def __init__(
        self,
        limits=None,
        *,
        host="127.0.0.1",
        port=3310,
        unix_socket=None,
        enforce_signature_freshness=False,
    ):
        super().__init__(limits)

        if host != "127.0.0.1":
            raise ScannerConfigurationError(
                "ClamD connections must use IPv4 loopback."
            )

        if type(port) is not int or not 1 <= port <= 65535:
            raise ScannerConfigurationError(
                "Invalid ClamD port."
            )

        if unix_socket is not None:
            if unix_socket not in (
                "/var/run/clamav/clamd.ctl",
                "/run/clamav/clamd.ctl",
            ):
                raise ScannerConfigurationError(
                    "Unsupported ClamD Unix socket path."
                )

            if not hasattr(socket, "AF_UNIX"):
                raise ScannerConfigurationError(
                    "Unix sockets are unavailable."
                )

            if port != 3310:
                raise ScannerConfigurationError(
                    "TCP port cannot be customized in Unix mode."
                )

        if type(enforce_signature_freshness) is not bool:
            raise ScannerConfigurationError(
                "Invalid signature freshness policy."
            )

        self._enforce_signature_freshness = (
            enforce_signature_freshness
        )

        self._unix_socket = unix_socket
        self._host = host
        self._port = port

    @property
    def name(self):
        return "clamav"

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise ScannerTimeoutError(
                "Scanner deadline exceeded."
            )

        return remaining

    def _connect(self, deadline):
        timeout = min(
            self.limits.connect_timeout,
            self._remaining(deadline),
        )

        if self._unix_socket is None:
            return socket.create_connection(
                (self._host, self._port),
                timeout=timeout,
            )

        connection = socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        )

        try:
            connection.settimeout(timeout)
            connection.connect(self._unix_socket)
            return connection

        except BaseException:
            connection.close()
            raise

    def _send(self, connection, data, deadline):
        connection.settimeout(
            self._remaining(deadline)
        )
        connection.sendall(data)

    def _receive(self, connection, deadline):
        response = bytearray()

        while len(response) < self.MAX_RESPONSE_BYTES:
            connection.settimeout(
                self._remaining(deadline)
            )

            chunk = connection.recv(
                min(
                    1024,
                    self.MAX_RESPONSE_BYTES - len(response),
                )
            )

            if not chunk:
                raise ScannerProtocolError(
                    "Incomplete scanner response."
                )

            response.extend(chunk)

            if b"\x00" in response:
                body, _, trailing = response.partition(b"\x00")

                if trailing:
                    raise ScannerProtocolError(
                        "Unexpected scanner response data."
                    )

                try:
                    return body.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise ScannerProtocolError(
                        "Invalid scanner response encoding."
                    ) from exc

        raise ScannerProtocolError(
            "Scanner response exceeded permitted size."
        )

    @staticmethod
    def _parse_verdict(response):
        if response == "stream: OK":
            return ScannerVerdict(
                ScanStatus.CLEAN,
                "SCAN_CLEAN",
            )

        if (
            response.startswith("stream: ")
            and response.endswith(" FOUND")
        ):
            signature = response[8:-6]

            if not signature.strip():
                raise ScannerProtocolError(
                    "Missing detection signature."
                )

            suspicious = signature.lower().startswith(
                (
                    "heuristics.",
                    "pua.",
                )
            )

            try:
                return ScannerVerdict(
                    (
                        ScanStatus.SUSPICIOUS
                        if suspicious
                        else ScanStatus.INFECTED
                    ),
                    (
                        "SUSPICIOUS_CONTENT"
                        if suspicious
                        else "MALWARE_DETECTED"
                    ),
                    signature,
                )
            except (TypeError, ValueError) as exc:
                raise ScannerProtocolError(
                    "Invalid detection signature."
                ) from exc

        if response.endswith(" ERROR"):
            return ScannerVerdict(
                ScanStatus.ERROR,
                "SCANNER_REPORTED_ERROR",
            )

        raise ScannerProtocolError(
            "Unexpected scanner verdict."
        )

    @classmethod
    def _signature_health(cls, version, *, now=None):
        if not isinstance(version, str):
            return ScannerHealth(
                False,
                "SCANNER_INVALID_VERSION",
            )

        match = cls.VERSION_PATTERN.fullmatch(version)

        if match is None:
            return ScannerHealth(
                False,
                "SCANNER_INVALID_VERSION",
            )

        (
            database,
            weekday,
            month,
            day,
            hour,
            minute,
            second,
            year,
        ) = match.groups()

        try:
            timestamp = datetime(
                int(year),
                cls.MONTHS[month],
                int(day),
                int(hour),
                int(minute),
                int(second),
                tzinfo=timezone.utc,
            )

            if cls.WEEKDAYS[timestamp.weekday()] != weekday:
                raise ValueError("Invalid weekday.")

        except (ValueError, OverflowError):
            return ScannerHealth(
                False,
                "SCANNER_INVALID_VERSION",
            )

        if now is None:
            now = datetime.now(timezone.utc)

        age = now - timestamp

        if age < -cls.MAX_FUTURE_SKEW:
            return ScannerHealth(
                False,
                "SCANNER_SIGNATURE_FUTURE",
                version,
            )

        if age >= cls.MAX_SIGNATURE_AGE:
            return ScannerHealth(
                False,
                "SCANNER_SIGNATURE_STALE",
                version,
            )

        return ScannerHealth(
            True,
            "SCANNER_READY",
            version,
        )

    def _require_fresh_signatures(self, deadline):
        version = self._command(
            b"zVERSION\x00",
            deadline,
        )

        health = self._signature_health(version)

        if not health.available:
            raise ScannerUnavailableError(
                health.reason_code
            )

        return version

    def scan(self, stream):
        deadline = (
            time.monotonic()
            + self.limits.scan_timeout
        )

        total_bytes = 0

        try:
            initial_version = None

            if self._enforce_signature_freshness:
                initial_version = self._require_fresh_signatures(
                    deadline
                )

            with self._connect(deadline) as connection:
                self._send(
                    connection,
                    b"zINSTREAM\x00",
                    deadline,
                )

                while True:
                    self._remaining(deadline)

                    read_size = min(
                        self.limits.chunk_bytes,
                        self.limits.max_file_bytes
                        - total_bytes + 1,
                    )

                    try:
                        chunk = stream.read(read_size)
                    except Exception as exc:
                        raise UploadInspectionError(
                            "Unable to read upload stream."
                        ) from exc

                    if not isinstance(chunk, bytes):
                        raise UploadInspectionError(
                            "Upload stream must return bytes."
                        )

                    if not chunk:
                        break

                    if len(chunk) > read_size:
                        raise UploadInspectionError(
                            "Invalid upload stream read size."
                        )

                    total_bytes += len(chunk)

                    if total_bytes > self.limits.max_file_bytes:
                        raise UploadLimitExceededError(
                            "Upload exceeded scanner size limit."
                        )

                    self._send(
                        connection,
                        struct.pack("!I", len(chunk)) + chunk,
                        deadline,
                    )

                if total_bytes == 0:
                    raise UploadInspectionError(
                        "Empty uploads cannot be scanned."
                    )

                self._send(
                    connection,
                    struct.pack("!I", 0),
                    deadline,
                )

                verdict = self._parse_verdict(
                    self._receive(connection, deadline)
                )

            if (
                verdict.is_clean
                and self._enforce_signature_freshness
            ):
                final_version = self._require_fresh_signatures(
                    deadline
                )

                if final_version != initial_version:
                    raise ScannerUnavailableError(
                        "Scanner database changed during inspection."
                    )

            self._remaining(deadline)

            return verdict

        except TimeoutError as exc:
            raise ScannerTimeoutError(
                "ClamD scan timed out."
            ) from exc

        except OSError as exc:
            raise ScannerUnavailableError(
                "ClamD connection failed."
            ) from exc

    def _command(self, command, deadline):
        with self._connect(deadline) as connection:
            self._send(connection, command, deadline)
            return self._receive(connection, deadline)

    def healthcheck(self):
        deadline = (
            time.monotonic()
            + self.limits.scan_timeout
        )

        try:
            if self._command(
                b"zPING\x00",
                deadline,
            ) != "PONG":
                return ScannerHealth(
                    False,
                    "SCANNER_INVALID_PING",
                )

            version = self._command(
                b"zVERSION\x00",
                deadline,
            )

            if not version.startswith("ClamAV "):
                return ScannerHealth(
                    False,
                    "SCANNER_INVALID_VERSION",
                )

            if self._enforce_signature_freshness:
                return self._signature_health(version)

            return ScannerHealth(
                True,
                "SCANNER_READY",
                version,
            )

        except (TimeoutError, ScannerTimeoutError):
            return ScannerHealth(
                False,
                "SCANNER_TIMEOUT",
            )

        except (OSError, UploadSecurityError, ValueError):
            return ScannerHealth(
                False,
                "SCANNER_UNAVAILABLE",
            )