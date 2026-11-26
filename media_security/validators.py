import io
import hashlib
import re
import unicodedata
import warnings

from dataclasses import dataclass
from pathlib import PurePosixPath

from PIL import Image, ImageOps, UnidentifiedImageError

from .exceptions import MediaValidationError
from .policy import (
    CHAT,
    COMMUNITY,
    MAX_CHAT_FILE_BYTES,
    MAX_COMMUNITY_FILE_BYTES,
    MAX_COMMUNITY_PHOTOS,
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_DIMENSION,
    IMAGE_TYPES,
    DOCUMENT_TYPES,
)


@dataclass(frozen=True, slots=True)
class ValidatedMedia:
    filename: str
    content: bytes
    content_type: str
    extension: str
    size: int
    sha256: str
    is_image: bool


def normalize_filename(filename):
    filename = unicodedata.normalize(
        "NFKC", str(filename or "")
    )

    filename = filename.replace(chr(92), "/")
    filename = filename.rsplit("/", 1)[-1]

    filename = re.sub(
        r"[^A-Za-z0-9._ -]",
        "_",
        filename,
    ).strip(" .")

    if not filename:
        raise MediaValidationError(
            "Invalid attachment filename."
        )

    if len(filename) > 150:
        raise MediaValidationError(
            "Attachment filename is too long."
        )

    return filename


def read_bounded(upload, limit):
    declared_size = getattr(upload, "size", None)

    if declared_size is not None:
        if declared_size <= 0:
            raise MediaValidationError(
                "Empty files are not allowed."
            )

        if declared_size > limit:
            raise MediaValidationError(
                "File exceeds the allowed size."
            )

    try:
        upload.seek(0)
        content = upload.read(limit + 1)
    except Exception as exc:
        raise MediaValidationError(
            "Unable to read uploaded file."
        ) from exc

    if not isinstance(content, bytes):
        raise MediaValidationError(
            "Invalid uploaded file."
        )

    if not content:
        raise MediaValidationError(
            "Empty files are not allowed."
        )

    if len(content) > limit:
        raise MediaValidationError(
            "File exceeds the allowed size."
        )

    return content


def sanitize_image(content, extension, limit):
    expected_format, _ = IMAGE_TYPES[extension]

    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "error",
                Image.DecompressionBombWarning,
            )

            with Image.open(io.BytesIO(content)) as probe:
                if probe.format != expected_format:
                    raise MediaValidationError(
                        "Image content does not match its extension."
                    )

                width, height = probe.size

                if (
                    width <= 0
                    or height <= 0
                    or width * height > MAX_IMAGE_PIXELS
                ):
                    raise MediaValidationError(
                        "Image dimensions exceed the security limit."
                    )

                if getattr(probe, "is_animated", False):
                    raise MediaValidationError(
                        "Animated image uploads are not supported."
                    )

                probe.verify()

            with Image.open(io.BytesIO(content)) as source:
                source.load()

                image = ImageOps.exif_transpose(source)

                image.thumbnail(
                    (
                        MAX_IMAGE_DIMENSION,
                        MAX_IMAGE_DIMENSION,
                    ),
                    Image.Resampling.LANCZOS,
                )

                has_alpha = (
                    "A" in image.getbands()
                    or "transparency" in image.info
                )

                mode = "RGBA" if has_alpha else "RGB"

                converted = image.convert(mode)

                clean = Image.new(mode, converted.size)
                clean.paste(converted)

                output = io.BytesIO()

                clean.save(
                    output,
                    format="WEBP",
                    quality=85,
                    method=4,
                )

                sanitized = output.getvalue()

                clean.close()
                converted.close()

    except MediaValidationError:
        raise

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ) as exc:
        raise MediaValidationError(
            "Invalid or unsafe image."
        ) from exc

    if not sanitized or len(sanitized) > limit:
        raise MediaValidationError(
            "Processed image exceeds the allowed size."
        )

    return sanitized


def validate_document(content, extension):
    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise MediaValidationError(
                "Invalid PDF file signature."
            )

        if b"%%EOF" not in content[-2048:]:
            raise MediaValidationError(
                "Incomplete or invalid PDF file."
            )

    elif extension == ".txt":
        try:
            decoded = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise MediaValidationError(
                "Text files must contain valid UTF-8."
            ) from exc

        if any(
            ord(character) < 32
            and character not in (
                chr(9), chr(10), chr(13)
            )
            for character in decoded
        ):
            raise MediaValidationError(
                "Binary or invalid text content."
            )

    else:
        raise MediaValidationError(
            "Unsupported document format."
        )


def validate_upload(upload, scope):
    if scope not in (CHAT, COMMUNITY):
        raise MediaValidationError(
            "Invalid media scope."
        )

    filename = normalize_filename(
        getattr(upload, "name", "")
    )

    extension = PurePosixPath(
        filename
    ).suffix.lower()

    limit = (
        MAX_CHAT_FILE_BYTES
        if scope == CHAT
        else MAX_COMMUNITY_FILE_BYTES
    )

    is_image = extension in IMAGE_TYPES

    if not is_image:
        if (
            scope != CHAT
            or extension not in DOCUMENT_TYPES
        ):
            raise MediaValidationError(
                "This file type is not allowed."
            )

    content = read_bounded(upload, limit)

    if is_image:
        content = sanitize_image(
            content,
            extension,
            limit,
        )

        filename = (
            PurePosixPath(filename).stem + ".webp"
        )

        extension = ".webp"
        content_type = "image/webp"

    else:
        validate_document(content, extension)

        content_type = DOCUMENT_TYPES[extension]

    return ValidatedMedia(
        filename=filename,
        content=content,
        content_type=content_type,
        extension=extension,
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        is_image=is_image,
    )


def validate_community_photos(uploads):
    uploads = list(uploads)

    if len(uploads) > MAX_COMMUNITY_PHOTOS:
        raise MediaValidationError(
            "A maximum of four photos is allowed."
        )

    return [
        validate_upload(upload, COMMUNITY)
        for upload in uploads
    ]
