"""DeCode integration with NetVibe Control.

This package does not register a Django app or initiate network traffic.
"""

from .config import (
    ControlIntegrationError,
    create_control_client,
    is_control_enabled,
)

__all__ = [
    "ControlIntegrationError",
    "create_control_client",
    "is_control_enabled",
]
