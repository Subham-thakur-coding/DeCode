class MediaSecurityError(Exception):
    pass


class MediaValidationError(MediaSecurityError):
    pass


class MediaStorageError(MediaSecurityError):
    pass
