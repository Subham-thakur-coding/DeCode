"""Independent runtime restrictions for upload scanner selection."""

import os

from django.conf import settings

from security.configuration import ScannerConfiguration
from security.exceptions import ScannerConfigurationError


PRODUCTION_ENVIRONMENT_MARKERS = frozenset({
    "RENDER",
    "RENDER_SERVICE_ID",
    "RENDER_EXTERNAL_HOSTNAME",
    "RENDER_INSTANCE_ID",
})


def requires_production_scanner():
    """Treat non-debug and Render runtimes as production."""

    if not settings.configured:
        raise ScannerConfigurationError(
            "Django runtime configuration is unavailable."
        )

    if settings.DEBUG is not True:
        return True

    return any(
        marker in os.environ
        for marker in PRODUCTION_ENVIRONMENT_MARKERS
    )


def enforce_runtime_scanner_policy(
    configuration: ScannerConfiguration,
):
    """Reject scanner configurations unsafe for the actual runtime."""

    if not isinstance(
        configuration,
        ScannerConfiguration,
    ):
        raise ScannerConfigurationError(
            "Invalid runtime scanner configuration."
        )

    if requires_production_scanner():
        if configuration.mode != "production":
            raise ScannerConfigurationError(
                "Development scanner is prohibited "
                "in the production runtime."
            )

        if configuration.provider != "remote-clamav":
            raise ScannerConfigurationError(
                "Production requires authenticated "
                "remote scanner transport."
            )

        return configuration

    if configuration.mode != "development":
        raise ScannerConfigurationError(
            "Unsupported development scanner configuration."
        )

    if configuration.provider != "clamav":
        raise ScannerConfigurationError(
            "Unsupported development scanner provider."
        )

    if configuration.host != "127.0.0.1":
        raise ScannerConfigurationError(
            "Development scanner must use loopback."
        )

    return configuration
