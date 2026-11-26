
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from chat.models import Message
from chat.services import can_access_conversation
from community.models import CommunityPost, PostComment
from projects.models import Project

from media_security.models import MediaReservation
from moderation.models import ModerationReport
from moderation.permissions import is_active_authenticated_user


User = get_user_model()


def _require_reporter(reporter):
    if not is_active_authenticated_user(reporter):
        raise ValidationError(
            "Only active, authenticated users can submit reports."
        )

    if not User.objects.filter(
        pk=reporter.pk,
        is_active=True,
    ).exists():
        raise ValidationError(
            "The reporting account is not active."
        )


def _validate_target_id(target_id):
    if isinstance(target_id, bool):
        raise ValidationError("Invalid report target ID.")

    try:
        value = int(target_id)
    except (TypeError, ValueError, OverflowError):
        raise ValidationError("Invalid report target ID.")

    if value < 1 or str(value) != str(target_id):
        raise ValidationError("Invalid report target ID.")

    return value


def _media_evidence(items):
    return [
        {
            "id": item.pk,
            "filename": item.filename,
            "content_type": item.content_type,
            "size": item.size,
            "sha256": item.sha256,
        }
        for item in items
    ]


def _resolve_target(reporter, target_type, target_id):
    target_id = _validate_target_id(target_id)

    if target_type == ModerationReport.TargetType.USER:
        target = User.objects.filter(
            pk=target_id,
            is_active=True,
        ).first()

        if target is None:
            raise ValidationError("Developer not found.")

        if target.pk == reporter.pk:
            raise ValidationError(
                "You cannot report your own account."
            )

        return {
            "target_type": target_type,
            "target_id": target.pk,
            "reported_user_id": target.pk,
            "email": target.email,
        }

    if target_type == ModerationReport.TargetType.POST:
        target = CommunityPost.objects.filter(
            pk=target_id,
            status=CommunityPost.Status.PUBLISHED,
        ).first()

        if target is None:
            raise ValidationError("Post not found.")

        return {
            "target_type": target_type,
            "target_id": target.pk,
            "author_id": target.author_id,
            "content": target.content,
            "created_at": target.created_at.isoformat(),
            "photos": _media_evidence(
                target.photos.filter(
                    reservation__state=MediaReservation.State.STORED,
                    reservation__scope="COMMUNITY",
                ).order_by("position")
            ),
        }

    if target_type == ModerationReport.TargetType.COMMENT:
        target = PostComment.objects.filter(
            pk=target_id,
            status=PostComment.Status.PUBLISHED,
            post__status=CommunityPost.Status.PUBLISHED,
        ).first()

        if target is None:
            raise ValidationError("Comment not found.")

        return {
            "target_type": target_type,
            "target_id": target.pk,
            "post_id": target.post_id,
            "author_id": target.author_id,
            "content": target.content,
            "gif_url": target.gif_url,
            "created_at": target.created_at.isoformat(),
        }

    if target_type == ModerationReport.TargetType.PROJECT:
        target = (
            Project.objects.filter(
                pk=target_id,
                is_public=True,
            )
            .exclude(status=Project.Status.DRAFT)
            .first()
        )

        if target is None:
            raise ValidationError("Project not found.")

        return {
            "target_type": target_type,
            "target_id": target.pk,
            "owner_id": target.owner_id,
            "title": target.title,
            "summary": target.summary,
            "description": target.description,
            "status": target.status,
        }

    if target_type == ModerationReport.TargetType.MESSAGE:
        target = (
            Message.objects.select_related("conversation")
            .filter(pk=target_id)
            .first()
        )

        if target is None:
            raise ValidationError("Message not found.")

        conversation = target.conversation

        if not can_access_conversation(
            conversation,
            reporter,
        ):
            raise ValidationError(
                "You cannot report a message from a conversation "
                "you cannot access."
            )

        return {
            "target_type": target_type,
            "target_id": target.pk,
            "conversation_id": conversation.pk,
            "conversation_type": conversation.conversation_type,
            "sender_id": target.sender_id,
            "body": target.body,
            "created_at": target.created_at.isoformat(),
            "attachments": _media_evidence(
                target.attachments.filter(
                    deleted_at__isnull=True,
                    message__deleted_at__isnull=True,
                    message__has_attachment=True,
                    reservation__state=MediaReservation.State.STORED,
                    reservation__scope="CHAT",
                ).order_by("pk")
            ),
        }

    raise ValidationError("Unsupported report target type.")


@transaction.atomic
def submit_report(
    *,
    reporter,
    target_type,
    target_id,
    reason,
    description="",
):
    _require_reporter(reporter)

    valid_reasons = {
        choice.value
        for choice in ModerationReport.Reason
        if choice != ModerationReport.Reason.MALWARE
    }

    if reason not in valid_reasons:
        raise ValidationError("Invalid report reason.")

    if not isinstance(description, str):
        raise ValidationError(
            "Invalid report description."
        )

    description = description.strip()

    if len(description) > 2000:
        raise ValidationError(
            "Report description cannot exceed 2000 characters."
        )

    evidence = _resolve_target(
        reporter,
        target_type,
        target_id,
    )

    report = ModerationReport(
        reporter=reporter,
        target_type=target_type,
        target_id=evidence["target_id"],
        reason=reason,
        description=description,
        evidence_snapshot=json.dumps(
            evidence,
            ensure_ascii=False,
        ),
    )

    report.full_clean()
    report.save()

    return report
