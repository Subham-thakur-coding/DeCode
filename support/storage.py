
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateBugScreenshotStorage(FileSystemStorage):
    """
    Store bug screenshots outside the public MEDIA_ROOT.

    Files must only be accessed through an authenticated,
    ownership-checked or admin-authorized Django view.
    """

    def __init__(self):
        super().__init__(
            location=settings.BASE_DIR / "private_support_media",
            base_url=None,
        )

    def url(self, name):
        """
        Prevent generating a public media URL.
        """
        raise ValueError(
            "Bug screenshots do not have public URLs."
        )
