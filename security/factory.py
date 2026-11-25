"""Centralized construction of configured upload scanning services."""

from collections.abc import Mapping

from security.backends.clamav import ClamAVBackend
from security.backends.remote import RemoteScannerBackend
from security.configuration import ScannerConfiguration
from security.exceptions import ScannerConfigurationError
from security.services import UploadScanningService
from security.runtime_policy import enforce_runtime_scanner_policy


def create_scanner_backend(
    configuration: ScannerConfiguration,
):
    """Construct an explicitly supported scanner backend."""

    if not isinstance(
        configuration,
        ScannerConfiguration,
    ):
        raise ScannerConfigurationError(
            "Invalid scanner configuration object."
        )

    enforce_runtime_scanner_policy(configuration)

    if (
        configuration.mode == "development"
        and configuration.provider == "clamav"
        and configuration.host == "127.0.0.1"
    ):
        return ClamAVBackend(
            host=configuration.host,
            port=configuration.port,
            limits=configuration.limits,
        )

    if (
        configuration.mode == "production"
        and configuration.provider == "remote-clamav"
    ):
        return RemoteScannerBackend(
            endpoint=configuration.endpoint,
            token=configuration.token,
            limits=configuration.limits,
        )

    raise ScannerConfigurationError(
        "Unsupported scanner transport."
    )


def create_scanning_service(
    environment: Mapping[str, str] | None = None,
) -> UploadScanningService:
    """Construct a service without disabling inspection on failure."""

    configuration = ScannerConfiguration.from_environment(
        environment
    )

    backend = create_scanner_backend(configuration)

    return UploadScanningService(backend)
