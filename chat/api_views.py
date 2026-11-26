from security.bounded_json import loads_bounded_json
import logging

from functools import wraps

from django.core.exceptions import (
    PermissionDenied,
    RequestDataTooBig,
    ValidationError,
)
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_POST,
)

from media_security.exceptions import (
    MediaSecurityError,
    MediaStorageError,
)
from media_security.quotas import MediaQuotaError

from .models import Conversation
from .attachment_services import send_attachment_message
from .message_actions import (
    reply_to_message,
    edit_message,
    delete_message_for_everyone,
)
from .media_access import (
    warning_payload,
    authorize_download,
    authorize_image_preview,
)
from .services import can_access_conversation
from .realtime import publish_message_change


logger = logging.getLogger(__name__)


def api_response(payload, status=200):

    response = JsonResponse(
        payload,
        status=status,
    )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response


def authenticated_api(view):

    @wraps(view)
    def wrapped(request, *args, **kwargs):

        if (
            not request.user.is_authenticated
            or not request.user.is_active
        ):
            return api_response(
                {"error": "Authentication required."},
                status=401,
            )

        try:
            return view(
                request,
                *args,
                **kwargs,
            )

        except PermissionDenied:

            return api_response(
                {"error": "Access denied."},
                status=403,
            )

        except ValidationError as exc:

            return api_response(
                {"error": " ".join(exc.messages)},
                status=400,
            )

        except MediaQuotaError as exc:

            return api_response(
                {"error": str(exc)},
                status=429,
            )

        except MediaStorageError:

            return api_response(
                {
                    "error":
                        "Media storage is temporarily unavailable."
                },
                status=503,
            )

        except MediaSecurityError as exc:

            return api_response(
                {"error": str(exc)},
                status=400,
            )

        except Exception as exc:

            logger.error(
                "Chat API operation failed: %s",
                type(exc).__name__,
            )

            return api_response(
                {"error": "Unable to complete the operation."},
                status=500,
            )

    return wrapped


def read_json(request):

    limit = 32768

    if request.content_type != "application/json":
        raise ValidationError("JSON request required.")

    try:
        declared = int(
            request.META.get("CONTENT_LENGTH") or 0
        )

    except (TypeError, ValueError):
        raise ValidationError(
            "Invalid request size."
        ) from None

    if not 0 <= declared <= limit:
        raise ValidationError("Request is too large.")

    try:
        raw = request.body

    except RequestDataTooBig:
        raise ValidationError(
            "Request is too large."
        ) from None

    if len(raw) > limit:
        raise ValidationError("Request is too large.")

    try:
        payload = loads_bounded_json(raw)

    except (ValueError, UnicodeError, RecursionError):
        raise ValidationError(
            "Invalid JSON request."
        ) from None

    if not isinstance(payload, dict):
        raise ValidationError("Invalid request data.")

    return payload


def get_conversation(request, conversation_id):

    conversation = Conversation.objects.filter(
        pk=conversation_id,
    ).first()

    if (
        conversation is None
        or not can_access_conversation(
            conversation,
            request.user,
        )
    ):
        raise PermissionDenied(
            "Conversation unavailable."
        )

    return conversation


def serialize_message(message):

    deleted = message.deleted_at is not None

    attachments = []

    if not deleted:

        active_attachments = getattr(
            message,
            "_decode_active_attachments",
            None,
        )

        if active_attachments is None:
            active_attachments = (
                message.attachments
                .filter(
                    deleted_at__isnull=True,
                    reservation__state="STORED",
                )
                .order_by("pk")
            )

        for attachment in active_attachments:

            attachments.append({
                "id": attachment.pk,
                "filename": attachment.filename,
                "size": attachment.size,
                "content_type": attachment.content_type,
                "is_image": attachment.is_image,
                "malware_scanned": False,
            })

    return {
        "id": message.pk,
        "conversation_id": message.conversation_id,
        "sender_id": message.sender_id,
        "body": "" if deleted else message.body,
        "client_message_id": (
            str(message.client_message_id)
            if message.client_message_id
            else None
        ),
        "reply_to_id": (
            None if deleted else message.reply_to_id
        ),
        "created_at": message.created_at.isoformat(),
        "edited_at": (
            message.edited_at.isoformat()
            if message.edited_at and not deleted
            else None
        ),
        "deleted_at": (
            message.deleted_at.isoformat()
            if deleted
            else None
        ),
        "is_deleted": deleted,
        "attachments": attachments,
    }


@transaction.non_atomic_requests
@require_POST
@csrf_protect
@never_cache
@authenticated_api
def upload_attachment(request, conversation_id):

    conversation = get_conversation(
        request,
        conversation_id,
    )

    if request.content_type != "multipart/form-data":

        raise ValidationError(
            "Multipart upload required."
        )

    uploads = request.FILES.getlist("attachment")

    total_files = sum(
        len(items)
        for _, items in request.FILES.lists()
    )

    if len(uploads) != 1 or total_files != 1:

        raise ValidationError(
            "Exactly one attachment is required."
        )

    reply_to_id = request.POST.get(
        "reply_to_id",
        "",
    )

    if reply_to_id:

        if (
            not reply_to_id.isascii()
            or not reply_to_id.isdigit()
            or len(reply_to_id) > 18
        ):
            raise ValidationError(
                "Invalid reply message."
            )

        reply_to_id = int(reply_to_id)

    else:

        reply_to_id = None

    message, created = send_attachment_message(
        conversation,
        request.user,
        uploads[0],
        body=request.POST.get("body", ""),
        client_message_id=request.POST.get(
            "client_message_id"
        ),
        reply_to_id=reply_to_id,
    )

    if created:
        publish_message_change(message, "created")

    return api_response(
        {
            "message": serialize_message(message),
            "created": created,
        },
        status=201 if created else 200,
    )


@require_POST
@csrf_protect
@never_cache
@authenticated_api
def reply_message(request, conversation_id):

    conversation = get_conversation(
        request,
        conversation_id,
    )

    data = read_json(request)

    message, created = reply_to_message(
        conversation,
        request.user,
        data.get("reply_to_id"),
        data.get("body"),
        data.get("client_message_id"),
    )

    if created:
        publish_message_change(message, "created")

    return api_response(
        {
            "message": serialize_message(message),
            "created": created,
        },
        status=201 if created else 200,
    )


@require_POST
@csrf_protect
@never_cache
@authenticated_api
def update_message(
    request,
    conversation_id,
    message_id,
):

    conversation = get_conversation(
        request,
        conversation_id,
    )

    data = read_json(request)

    message, changed = edit_message(
        conversation,
        request.user,
        message_id,
        data.get("body"),
    )

    if changed:
        publish_message_change(message, "edited")

    return api_response({
        "message": serialize_message(message),
        "changed": changed,
    })


@require_POST
@csrf_protect
@never_cache
@authenticated_api
def remove_message(
    request,
    conversation_id,
    message_id,
):

    conversation = get_conversation(
        request,
        conversation_id,
    )

    message, changed = delete_message_for_everyone(
        conversation,
        request.user,
        message_id,
    )

    if changed:
        publish_message_change(message, "deleted")

    return api_response({
        "message": serialize_message(message),
        "changed": changed,
    })


@require_GET
@never_cache
@authenticated_api
def attachment_warning(request, attachment_id):

    return api_response(
        warning_payload(
            request.user,
            attachment_id,
        )
    )


@require_POST
@csrf_protect
@never_cache
@authenticated_api
def download_attachment(request, attachment_id):

    data = read_json(request)

    url = authorize_download(
        request.user,
        attachment_id,
        acknowledged=data.get("acknowledged"),
        warning_token=data.get("warning_token"),
    )

    return api_response({
        "download_url": url,
        "expires_in": 60,
    })


@require_GET
@never_cache
@authenticated_api
def preview_attachment(request, attachment_id):

    url = authorize_image_preview(
        request.user,
        attachment_id,
    )

    return api_response({
        "preview_url": url,
        "expires_in": 60,
    })
