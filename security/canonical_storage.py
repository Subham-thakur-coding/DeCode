from io import BytesIO
import hashlib

from security.storage_approval import (
    StorageApprovalError,
    require_storage_approval,
    _uploads,
)
from security.streams import (
    ReadOnlyUploadStream,
    VerifiedUploadedFile,
)


def create_canonical_upload(upload):
    """Reconstruct storage content from inspected bytes."""

    approval = require_storage_approval(upload)

    try:
        source = upload.file

        if type(source) is not ReadOnlyUploadStream:
            raise StorageApprovalError(
                "Invalid approved storage stream."
            )

        content = BytesIO.getvalue(source)

        if (
            type(content) is not bytes
            or len(content) != approval.size_bytes
            or hashlib.sha256(content).hexdigest()
            != approval.sha256
        ):
            raise StorageApprovalError(
                "Canonical storage integrity mismatch."
            )

        canonical = VerifiedUploadedFile(
            content=content,
            name=approval.name,
            content_type=approval.content_type,
            charset=approval.charset,
        )

        try:
            _uploads.register(canonical, approval)
            require_storage_approval(canonical)
        except Exception:
            canonical.close()
            raise

        return canonical

    except StorageApprovalError:
        raise
    except Exception as exc:
        raise StorageApprovalError(
            "Canonical storage preparation failed."
        ) from exc
