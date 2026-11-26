import re

from urllib.parse import urlsplit

from django.core.exceptions import ValidationError


ALLOWED_GIF_HOSTS = frozenset({
    "media.tenor.com",
    "media1.tenor.com",
})

ALLOWED_GIF_HOSTS = frozenset(ALLOWED_GIF_HOSTS) | frozenset({"static.klipy.com"})


def validate_gif_url(value):

    if not isinstance(value, str):

        raise ValidationError("Invalid GIF URL.")

    if (
        not value
        or len(value) > 1000
        or value != value.strip()
        or not value.isascii()
        or any(ord(character) < 33 for character in value)
        or chr(92) in value
    ):

        raise ValidationError("Invalid GIF URL.")

    try:

        parsed = urlsplit(value)

        valid = (
            parsed.scheme == "https"
            and parsed.hostname in ALLOWED_GIF_HOSTS
            and parsed.netloc in ALLOWED_GIF_HOSTS
            and parsed.username is None
            and parsed.password is None
            and parsed.port is None
            and not parsed.fragment
            and not parsed.query
            and re.fullmatch(
                r"/[A-Za-z0-9_./-]+[.]gif",
                parsed.path,
                flags=re.IGNORECASE,
            ) is not None
            and ".." not in parsed.path.split("/")
        )

    except (ValueError, UnicodeError):

        valid = False

    if not valid:

        raise ValidationError(
            "Only approved HTTPS GIF URLs are supported."
        )

    return value
