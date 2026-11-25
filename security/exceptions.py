"""Centralized upload security exceptions."""


class UploadSecurityError(Exception):
    """Base exception for upload security failures."""


class ScannerUnavailableError(UploadSecurityError):
    """The configured scanner cannot be reached."""


class ScannerTimeoutError(ScannerUnavailableError):
    """The scanner exceeded its permitted execution time."""


class ScannerProtocolError(UploadSecurityError):
    """The scanner returned an invalid or unexpected response."""


class ScannerConfigurationError(UploadSecurityError):
    """The scanner configuration is missing or invalid."""


class UploadInspectionError(UploadSecurityError):
    """The uploaded file could not be inspected safely."""


class UploadLimitExceededError(UploadInspectionError):
    """The uploaded file exceeded an inspection safety limit."""
