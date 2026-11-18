
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class WorkspacePrivateStorage(FileSystemStorage):
    """
    Store workspace resources outside public MEDIA_ROOT.

    Files must be accessed through authenticated Django views,
    never through a direct public URL.
    """

    def __init__(self, location=None):
        super().__init__(
            location=location or settings.WORKSPACE_PRIVATE_ROOT,
            base_url=None,
            allow_overwrite=False,
        )

    def url(self, name):
        raise ValueError(
            "Private workspace files do not have public URLs."
        )
