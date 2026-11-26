from django.core import signing
from django.core.exceptions import PermissionDenied

from media_security.models import MediaReservation
from media_security.budget_enforcement import (
    authorize_signed_url_request,
)
from media_security.policy import CHAT, DOWNLOAD_WARNING
from media_security.storage import R2MediaStorage

from .models import MessageAttachment
from .services import can_access_conversation


WARNING_TOKEN_SALT = "decode.chat.download-warning.v1"
WARNING_TOKEN_TTL = 300


def get_accessible_attachment(user, attachment_id):

    attachment = (
        MessageAttachment.objects
        .select_related(
            "message__conversation",
            "reservation",
        )
        .filter(
            pk=attachment_id,
            deleted_at__isnull=True,
            message__deleted_at__isnull=True,
            message__has_attachment=True,
            reservation__state=MediaReservation.State.STORED,
            reservation__scope=CHAT,
        )
        .first()
    )

    if attachment is None:
        raise PermissionDenied(
            "Attachment unavailable."
        )

    if not can_access_conversation(
        attachment.message.conversation,
        user,
    ):
        raise PermissionDenied(
            "Attachment unavailable."
        )

    return attachment


def warning_payload(user, attachment_id):

    attachment = get_accessible_attachment(
        user,
        attachment_id,
    )

    token = signing.dumps(
        {
            "user": str(user.pk),
            "attachment": str(attachment.pk),
        },
        salt=WARNING_TOKEN_SALT,
    )

    return {
        "attachment_id": attachment.pk,
        "filename": attachment.filename,
        "size": attachment.size,
        "content_type": attachment.content_type,
        "malware_scanned": False,
        "warning": DOWNLOAD_WARNING,
        "warning_token": token,
        "acknowledgment_required": True,
    }


def authorize_download(
    user,
    attachment_id,
    *,
    acknowledged,
    warning_token,
):

    attachment = get_accessible_attachment(
        user,
        attachment_id,
    )

    if acknowledged is not True:
        raise PermissionDenied(
            "Security warning acknowledgment required."
        )

    if (
        not isinstance(warning_token, str)
        or not warning_token
        or len(warning_token) > 2048
    ):
        raise PermissionDenied(
            "Invalid security warning token."
        )

    try:

        payload = signing.loads(
            warning_token,
            salt=WARNING_TOKEN_SALT,
            max_age=WARNING_TOKEN_TTL,
        )

    except signing.BadSignature as exc:

        raise PermissionDenied(
            "Security warning token is invalid or expired."
        ) from exc

    expected = {
        "user": str(user.pk),
        "attachment": str(attachment.pk),
    }

    if payload != expected:

        raise PermissionDenied(
            "Security warning token does not match."
        )

    authorize_signed_url_request()

    storage = R2MediaStorage(CHAT)

    return storage.signed_download_url(
        attachment.reservation.object_key,
        attachment.filename,
    )


def authorize_image_preview(user, attachment_id):

    attachment = get_accessible_attachment(
        user,
        attachment_id,
    )

    if (
        not attachment.is_image
        or attachment.content_type != "image/webp"
    ):
        raise PermissionDenied(
            "Image preview unavailable."
        )

    authorize_signed_url_request()

    storage = R2MediaStorage(CHAT)

    return storage.signed_image_url(
        attachment.reservation.object_key,
    )
