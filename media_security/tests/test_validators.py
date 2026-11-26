import io
import hashlib

from PIL import Image

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from media_security.exceptions import MediaValidationError
from media_security.policy import CHAT, COMMUNITY
from media_security.validators import (
    validate_upload,
    validate_community_photos,
    normalize_filename,
)


def make_image(
    name="photo.png",
    image_format="PNG",
):
    output = io.BytesIO()

    Image.new(
        "RGB",
        (64, 64),
        "blue",
    ).save(output, format=image_format)

    return SimpleUploadedFile(
        name,
        output.getvalue(),
    )


class MediaValidationTests(SimpleTestCase):

    def test_chat_image(self):
        result = validate_upload(
            make_image(), CHAT
        )
        self.assertTrue(result.is_image)
        self.assertEqual(
            result.content_type, "image/webp"
        )

    def test_community_image(self):
        result = validate_upload(
            make_image(), COMMUNITY
        )
        self.assertEqual(
            result.filename, "photo.webp"
        )

    def test_image_output_format(self):
        result = validate_upload(
            make_image(), CHAT
        )
        with Image.open(
            io.BytesIO(result.content)
        ) as image:
            self.assertEqual(image.format, "WEBP")

    def test_jpeg(self):
        result = validate_upload(
            make_image("photo.jpg", "JPEG"),
            CHAT,
        )
        self.assertEqual(result.extension, ".webp")

    def test_hash_integrity(self):
        result = validate_upload(
            make_image(), CHAT
        )
        self.assertEqual(
            result.sha256,
            hashlib.sha256(
                result.content
            ).hexdigest(),
        )

    def test_text_document(self):
        result = validate_upload(
            SimpleUploadedFile(
                "notes.txt", b"Hello DeCode"
            ),
            CHAT,
        )
        self.assertFalse(result.is_image)

    def test_pdf_signature(self):
        result = validate_upload(
            SimpleUploadedFile(
                "document.pdf",
                b"%PDF-1.7\n%%EOF",
            ),
            CHAT,
        )
        self.assertEqual(
            result.content_type, "application/pdf"
        )

    def test_empty_file(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "empty.txt", b""
                ),
                CHAT,
            )

    def test_exact_size_limit(self):
        result = validate_upload(
            SimpleUploadedFile(
                "limit.txt",
                b"a" * 5_000_000,
            ),
            CHAT,
        )
        self.assertEqual(result.size, 5_000_000)

    def test_oversized_file(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "large.txt",
                    b"a" * 5_000_001,
                ),
                CHAT,
            )

    def test_fake_image(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "fake.png", b"not an image"
                ),
                CHAT,
            )

    def test_mismatched_image_extension(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                make_image("photo.jpg", "PNG"),
                CHAT,
            )

    def test_fake_pdf(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "fake.pdf", b"not a pdf"
                ),
                CHAT,
            )

    def test_incomplete_pdf(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "bad.pdf", b"%PDF-1.7"
                ),
                CHAT,
            )

    def test_binary_text(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "binary.txt", b"\x00\xff"
                ),
                CHAT,
            )

    def test_executable_formats_blocked(self):
        for extension in (
            "exe", "dll", "msi", "bat", "cmd",
            "ps1", "js", "html", "svg", "zip",
            "rar", "apk", "docm", "xlsm",
        ):
            with self.subTest(extension=extension):
                with self.assertRaises(
                    MediaValidationError
                ):
                    validate_upload(
                        SimpleUploadedFile(
                            f"file.{extension}",
                            b"test",
                        ),
                        CHAT,
                    )

    def test_community_document_blocked(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "notes.txt", b"hello"
                ),
                COMMUNITY,
            )

    def test_four_community_photos(self):
        result = validate_community_photos([
            make_image() for _ in range(4)
        ])
        self.assertEqual(len(result), 4)

    def test_five_community_photos_blocked(self):
        with self.assertRaises(MediaValidationError):
            validate_community_photos([
                make_image() for _ in range(5)
            ])

    def test_filename_normalization(self):
        self.assertEqual(
            normalize_filename("../../photo.png"),
            "photo.png",
        )

    def test_invalid_scope(self):
        with self.assertRaises(MediaValidationError):
            validate_upload(
                make_image(), "UNKNOWN"
            )

    def test_animated_image_blocked(self):
        output = io.BytesIO()

        first = Image.new("RGB", (16, 16), "red")
        second = Image.new("RGB", (16, 16), "blue")

        first.save(
            output,
            format="GIF",
            save_all=True,
            append_images=[second],
            duration=100,
            loop=0,
        )

        with self.assertRaises(MediaValidationError):
            validate_upload(
                SimpleUploadedFile(
                    "animated.gif",
                    output.getvalue(),
                ),
                CHAT,
            )
