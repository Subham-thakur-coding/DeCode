
"""
DeCode developer avatar field.

Preserves Django's ImageFieldFile behavior while
providing a profile-based URL for private cloud avatars.
"""

from django.db.models.fields.files import (
    ImageField,
    ImageFieldFile,
)
from django.urls import reverse

from config.avatar_storage_config import (
    appwrite_avatar_storage_enabled,
)


class DeveloperAvatarFieldFile(ImageFieldFile):
    """
    Avatar file associated with a DeveloperProfile.

    Local storage:
        Uses the normal Django media URL.

    Appwrite storage:
        Uses a Django endpoint identified by the
        owning developer's username.
    """

    @property
    def url(self):
        self._require_file()

        if not appwrite_avatar_storage_enabled():
            return self.storage.url(self.name)

        username = getattr(
            self.instance,
            "username",
            None,
        )

        if not username:
            raise ValueError(
                "An avatar URL requires a developer username."
            )

        return reverse(
            "profiles:avatar_file",
            kwargs={"username": username},
        )


class DeveloperAvatarField(ImageField):
    """
    ImageField with profile-aware avatar URL generation.
    """

    attr_class = DeveloperAvatarFieldFile
