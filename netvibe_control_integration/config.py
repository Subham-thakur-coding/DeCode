"""Secure, opt-in NetVibe Control SDK configuration."""

import os
from collections.abc import Mapping

from netvibe_control_sdk import ControlClient, ControlClientConfig
from netvibe_control_sdk.transport import ControlConfigurationError


class ControlIntegrationError(RuntimeError):
    """Safe configuration error without credential disclosure."""


def is_control_enabled(
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Enable Control only when explicitly configured as true."""
    env = os.environ if environ is None else environ
    value = env.get("NETVIBE_CONTROL_ENABLED", "")

    return isinstance(value, str) and value.strip().lower() == "true"


def create_control_client(
    environ: Mapping[str, str] | None = None,
) -> ControlClient | None:
    """Construct a Control client without making HTTP requests.

    Returns None when disabled. Invalid enabled configurations
    raise ControlIntegrationError without exposing secrets.
    """
    env = os.environ if environ is None else environ

    if not is_control_enabled(env):
        return None

    base_url = env.get("NETVIBE_CONTROL_BASE_URL", "")
    token = env.get("NETVIBE_CONTROL_API_TOKEN", "")

    if not isinstance(base_url, str) or not isinstance(token, str):
        raise ControlIntegrationError(
            "NetVibe Control configuration is invalid."
        )

    base_url = base_url.strip()
    token = token.strip()

    if not base_url or not token:
        raise ControlIntegrationError(
            "NetVibe Control is enabled but required configuration "
            "is missing."
        )

    try:
        config = ControlClientConfig(
            base_url=base_url,
            token=token,
            timeout=5.0,
            retries=2,
            retry_delay=0.25,
        )
        return ControlClient(config)
    except (
        ControlConfigurationError,
        ValueError,
        TypeError,
        RuntimeError,
    ):
        raise ControlIntegrationError(
            "NetVibe Control configuration is invalid."
        ) from None
