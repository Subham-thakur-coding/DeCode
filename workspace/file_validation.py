
import csv
import io
import zipfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.exceptions import ValidationError


ALLOWED_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".md",
    ".csv",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".zip",
}

MAX_ZIP_ENTRIES = 1000
MAX_ZIP_UNCOMPRESSED_SIZE = 100 * 1024 * 1024


def validate_workspace_file(uploaded_file):
    """
    Validate a workspace upload before saving it.

    This performs basic format checks, not malware scanning.
    """

    if not uploaded_file:
        raise ValidationError("Please select a file.")

    extension = Path(uploaded_file.name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            "This file type is not allowed."
        )

    max_size = settings.WORKSPACE_MAX_FILE_SIZE

    if uploaded_file.size > max_size:
        raise ValidationError(
            "The file must not exceed 10 MB."
        )

    if uploaded_file.size == 0:
        raise ValidationError(
            "Empty files are not allowed."
        )

    original_position = uploaded_file.tell()

    try:
        uploaded_file.seek(0)

        header = uploaded_file.read(32)

        if extension == ".pdf":
            if not header.startswith(b"%PDF-"):
                raise ValidationError(
                    "The file is not a valid PDF."
                )

        elif extension == ".png":
            if not header.startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise ValidationError(
                    "The file is not a valid PNG image."
                )

        elif extension in {".jpg", ".jpeg"}:
            if not header.startswith(b"\xff\xd8\xff"):
                raise ValidationError(
                    "The file is not a valid JPEG image."
                )

        elif extension == ".webp":
            if not (
                header.startswith(b"RIFF")
                and header[8:12] == b"WEBP"
            ):
                raise ValidationError(
                    "The file is not a valid WebP image."
                )

        elif extension == ".zip":
            uploaded_file.seek(0)

            try:
                with zipfile.ZipFile(uploaded_file) as archive:
                    entries = archive.infolist()

                    if len(entries) > MAX_ZIP_ENTRIES:
                        raise ValidationError(
                            "The ZIP contains too many files."
                        )

                    total_size = 0

                    for entry in entries:
                        name = entry.filename.replace("\\", "/")
                        path = PurePosixPath(name)

                        if (
                            path.is_absolute()
                            or ".." in path.parts
                            or name.startswith("/")
                            or ":" in name
                        ):
                            raise ValidationError(
                                "The ZIP contains an unsafe path."
                            )

                        if entry.flag_bits & 0x1:
                            raise ValidationError(
                                "Encrypted ZIP files are not allowed."
                            )

                        total_size += entry.file_size

                        if total_size > MAX_ZIP_UNCOMPRESSED_SIZE:
                            raise ValidationError(
                                "The ZIP contains too much data."
                            )

                        file_mode = (entry.external_attr >> 16) & 0o170000

                        if file_mode == 0o120000:
                            raise ValidationError(
                                "ZIP symbolic links are not allowed."
                            )

            except (
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                EOFError,
            ) as exc:
                raise ValidationError(
                    "The ZIP archive is invalid."
                ) from exc

        elif extension in {".txt", ".md", ".csv"}:
            uploaded_file.seek(0)

            try:
                content = uploaded_file.read()
                content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValidationError(
                    "Text files must use UTF-8 encoding."
                ) from exc

    finally:
        uploaded_file.seek(original_position)
