from unittest.mock import patch

from security.backends.clamav import ClamAVBackend
from security.enforcement import UploadEnforcementService
from security.backends.base import ScannerVerdict
from security.results import ScanStatus
from security.services import UploadScanningService


def make_approved_upload(upload):
    backend = ClamAVBackend()

    def controlled_scan(stream):
        while stream.read(65536):
            pass

        return ScannerVerdict(
            status=ScanStatus.CLEAN,
            reason_code="SCAN_CLEAN",
        )

    with patch.object(
        backend,
        "scan",
        side_effect=controlled_scan,
    ):
        service = UploadEnforcementService(
            UploadScanningService(backend)
        )

        return service.inspect(upload)


def approved_fixture_file(content):
    """Create approved content for isolated storage fixtures."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    if isinstance(content, bytes):
        with SimpleUploadedFile(
            "fixture.txt",
            content,
            content_type="text/plain",
        ) as upload:
            return make_approved_upload(upload).create_upload()

    position = content.tell()

    try:
        content.seek(0)

        with SimpleUploadedFile(
            content.name or "fixture.txt",
            content.read(),
            content_type=getattr(
                content,
                "content_type",
                "application/octet-stream",
            ),
        ) as upload:
            return make_approved_upload(upload).create_upload()
    finally:
        content.seek(position)


def interrupted_approved_fixture(payload):
    """Simulate an interrupted write using approved test content."""
    upload = approved_fixture_file(payload)

    def interrupted_chunks(chunk_size=None):
        yield payload[:max(1, len(payload) // 2)]
        raise OSError("Simulated interrupted upload")

    upload.chunks = interrupted_chunks
    return upload
