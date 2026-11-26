import logging

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from media_security.exceptions import MediaStorageError
from media_security.lifecycle import upload_managed_media
from media_security.models import MediaReservation
from media_security.policy import CHAT
from media_security.quotas import (
    acquire_quota_lock,
    mark_cleanup_required,
)
from media_security.validators import validate_upload

from .models import Message, MessageAttachment
from .services import (
    require_chat_write_access,
    normalize_client_message_id,
)
from .message_actions import (
    lock_conversation,
    require_conversation_access,
    get_reply_target,
)


logger = logging.getLogger(__name__)


def normalize_caption(body):

    if not isinstance(body, str):
        raise ValidationError(
            "Message caption must be text."
        )

    body = body.strip()

    if len(body) > 5000:
        raise ValidationError(
            "Messages cannot exceed 5000 characters."
        )

    return body


def find_existing_attachment_message(
    conversation,
    sender,
    client_message_id,
    body,
    reply_to_id,
    validated,
):

    existing = Message.objects.filter(
        conversation=conversation,
        sender=sender,
        client_message_id=client_message_id,
    ).first()

    if existing is None:
        return None

    attachments = list(
        existing.attachments.filter(
            deleted_at__isnull=True,
        ).select_related("reservation")[:2]
    )

    if (
        existing.deleted_at is not None
        or existing.edited_at is not None
        or not existing.has_attachment
        or existing.body != body
        or existing.reply_to_id != reply_to_id
        or len(attachments) != 1
    ):
        raise ValidationError(
            "This message ID was already used."
        )

    attachment = attachments[0]

    if (
        attachment.sha256 != validated.sha256
        or attachment.filename != validated.filename
        or attachment.size != validated.size
        or attachment.content_type != validated.content_type
        or attachment.reservation.state
            != MediaReservation.State.STORED
    ):
        raise ValidationError(
            "This message ID was already used."
        )

    return existing


@transaction.atomic
def schedule_unbound_cleanup(reservation_id):

    acquire_quota_lock()

    reservation = (
        MediaReservation.objects.select_for_update()
        .get(pk=reservation_id)
    )

    if MessageAttachment.objects.filter(
        reservation_id=reservation.pk,
    ).exists():
        return False

    if reservation.state == MediaReservation.State.RELEASED:
        return False

    mark_cleanup_required(reservation.pk)

    return True


def retain_failed_upload_for_cleanup(reservation_id):

    try:
        schedule_unbound_cleanup(reservation_id)

    except Exception as exc:
        logger.warning(
            "Unable to schedule unbound chat media cleanup: %s",
            type(exc).__name__,
        )


@transaction.atomic
def check_upload_permission(
    conversation,
    sender,
    client_message_id,
    body,
    reply_to_id,
    validated,
):

    conversation = lock_conversation(conversation)

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    existing = find_existing_attachment_message(
        conversation,
        sender,
        client_message_id,
        body,
        reply_to_id,
        validated,
    )

    if existing is not None:
        return existing

    if reply_to_id is not None:
        get_reply_target(
            conversation,
            reply_to_id,
        )

    return None


@transaction.atomic
def bind_uploaded_attachment(
    conversation,
    sender,
    managed,
    validated,
    body,
    client_message_id,
    reply_to_id,
):

    conversation = lock_conversation(conversation)

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    existing = find_existing_attachment_message(
        conversation,
        sender,
        client_message_id,
        body,
        reply_to_id,
        validated,
    )

    if existing is not None:
        return existing, False

    target = None

    if reply_to_id is not None:
        target = get_reply_target(
            conversation,
            reply_to_id,
        )

    reservation = (
        MediaReservation.objects.select_for_update()
        .get(pk=managed.reservation_id)
    )

    stored = managed.media

    if (
        reservation.owner_id != sender.pk
        or reservation.scope != CHAT
        or reservation.state
            != MediaReservation.State.STORED
        or reservation.object_key != stored.key
        or reservation.size != stored.size
        or stored.scope != CHAT
        or stored.sha256 != validated.sha256
        or stored.size != validated.size
        or stored.filename != validated.filename
        or stored.content_type != validated.content_type
        or stored.is_image != validated.is_image
    ):
        raise MediaStorageError(
            "Attachment storage metadata is inconsistent."
        )

    if MessageAttachment.objects.filter(
        reservation_id=reservation.pk,
    ).exists():
        raise MediaStorageError(
            "Attachment reservation is already bound."
        )

    message = Message.objects.create(
        conversation=conversation,
        sender=sender,
        body=body,
        client_message_id=client_message_id,
        reply_to=target,
        has_attachment=True,
    )

    MessageAttachment.objects.create(
        message=message,
        reservation=reservation,
        filename=stored.filename,
        content_type=stored.content_type,
        size=stored.size,
        sha256=stored.sha256,
        is_image=stored.is_image,
    )

    conversation.updated_at = timezone.now()

    conversation.save(
        update_fields=["updated_at"],
    )

    return message, True


def send_attachment_message(
    conversation,
    sender,
    upload,
    *,
    body="",
    client_message_id=None,
    reply_to_id=None,
):

    if (
        connection.in_atomic_block
        or not connection.get_autocommit()
    ):
        raise MediaStorageError(
            "Attachment uploads require autocommit."
        )

    body = normalize_caption(body)

    if reply_to_id is not None and (
        type(reply_to_id) is not int
        or reply_to_id <= 0
    ):
        raise ValidationError(
            "Invalid reply message."
        )

    client_message_id = normalize_client_message_id(
        client_message_id
    )

    if client_message_id is None:
        raise ValidationError(
            "A client message ID is required for attachments."
        )

    require_conversation_access(
        conversation,
        sender,
    )

    require_chat_write_access(sender)

    validated = validate_upload(
        upload,
        CHAT,
    )

    existing = check_upload_permission(
        conversation,
        sender,
        client_message_id,
        body,
        reply_to_id,
        validated,
    )

    if existing is not None:
        return existing, False

    upload.seek(0)

    managed = upload_managed_media(
        sender,
        CHAT,
        upload,
    )

    try:
        message, created = bind_uploaded_attachment(
            conversation,
            sender,
            managed,
            validated,
            body,
            client_message_id,
            reply_to_id,
        )

    except Exception:

        retain_failed_upload_for_cleanup(
            managed.reservation_id
        )

        raise

    if not created:

        retain_failed_upload_for_cleanup(
            managed.reservation_id
        )

    return message, created
