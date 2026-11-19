
"""Transactional moderation enforcement services.

Enforcement actions do not automatically resolve moderation reports.
"""

from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.db import models, transaction

from community.models import CommunityPost, PostComment
from moderation.models import (
    AccountRestriction,
    ModerationAction,
    ModerationAuditLog,
    ModerationReport,
)
from moderation.permissions import (
    require_manage_moderation,
    require_review_report,
)


User = get_user_model()


def _validate_enforcement_reason(reason):
    """Validate and normalize a moderation enforcement reason."""
    if not isinstance(reason, str):
        raise ValidationError(
            "A valid enforcement reason is required."
        )

    reason = reason.strip()

    if not reason or len(reason) > 2000:
        raise ValidationError(
            "An enforcement reason of 1-2000 characters is required."
        )

    return reason


def _validate_assigned_report(*, report, moderator, target_type):
    """Require an active report assigned to the enforcing moderator."""
    require_review_report(moderator, report)

    if report.target_type != target_type:
        raise ValidationError(
            "This report does not target the required content type."
        )

    if report.status != ModerationReport.Status.IN_REVIEW:
        raise ValidationError(
            "The report must be in review before enforcement."
        )

    if report.reviewed_by_id != moderator.pk:
        raise PermissionDenied(
            "Only the assigned reviewer can enforce this report."
        )


@transaction.atomic
def hide_reported_post(*, report_id, moderator, reason):
    """Hide the exact published post identified by an assigned report."""
    require_manage_moderation(moderator)

    report = (
        ModerationReport.objects
        .select_for_update()
        .get(pk=report_id)
    )

    require_review_report(moderator, report)

    if report.target_type != ModerationReport.TargetType.POST:
        raise ValidationError(
            "This report does not target a community post."
        )

    if report.status != ModerationReport.Status.IN_REVIEW:
        raise ValidationError(
            "The report must be in review before enforcing a hide."
        )

    if report.reviewed_by_id != moderator.pk:
        raise PermissionDenied(
            "Only the assigned reviewer can enforce this report."
        )

    reason = _validate_enforcement_reason(reason)

    post = (
        CommunityPost.objects
        .select_for_update()
        .filter(pk=report.target_id)
        .first()
    )

    if post is None:
        raise ValidationError(
            "The reported community post no longer exists."
        )

    if post.status != CommunityPost.Status.PUBLISHED:
        raise ValidationError(
            "This community post is already hidden."
        )

    post.status = CommunityPost.Status.HIDDEN
    post.save(update_fields=["status", "updated_at"])

    action = ModerationAction.objects.create(
        report=report,
        moderator=moderator,
        action_type=ModerationAction.ActionType.HIDE_POST,
        reason=reason,
    )

    ModerationAuditLog.objects.create(
        actor=moderator,
        report=report,
        event_type="POST_HIDDEN",
        details={
            "post_id": post.pk,
            "action_id": action.pk,
            "moderator_id": moderator.pk,
            "reason": reason,
        },
    )

    return action


@transaction.atomic
def hide_reported_comment(*, report_id, moderator, reason):
    """Hide a reported comment without deleting or resolving its report."""
    require_manage_moderation(moderator)

    report = (
        ModerationReport.objects
        .select_for_update()
        .get(pk=report_id)
    )

    require_review_report(moderator, report)

    if report.target_type != ModerationReport.TargetType.COMMENT:
        raise ValidationError(
            "This report does not target a community comment."
        )

    if report.status != ModerationReport.Status.IN_REVIEW:
        raise ValidationError(
            "The report must be in review before enforcing a hide."
        )

    if report.reviewed_by_id != moderator.pk:
        raise PermissionDenied(
            "Only the assigned reviewer can enforce this report."
        )

    reason = _validate_enforcement_reason(reason)

    comment = (
        PostComment.objects
        .select_for_update()
        .filter(pk=report.target_id)
        .first()
    )

    if comment is None:
        raise ValidationError(
            "The reported community comment no longer exists."
        )

    if comment.status != PostComment.Status.PUBLISHED:
        raise ValidationError(
            "This community comment is already hidden."
        )

    comment.status = PostComment.Status.HIDDEN
    comment.save(update_fields=["status", "updated_at"])

    action = ModerationAction.objects.create(
        report=report,
        moderator=moderator,
        action_type=ModerationAction.ActionType.HIDE_COMMENT,
        reason=reason,
    )

    ModerationAuditLog.objects.create(
        actor=moderator,
        report=report,
        event_type="COMMENT_HIDDEN",
        details={
            "comment_id": comment.pk,
            "post_id": comment.post_id,
            "action_id": action.pk,
            "moderator_id": moderator.pk,
            "reason": reason,
        },
    )

    return action


@transaction.atomic
def restrict_reported_account(
    *,
    report_id,
    moderator,
    restriction_type,
    reason,
    expires_at=None,
):
    """Create an audited restriction against the developer in a user report.

    The report remains IN_REVIEW after enforcement.
    This service records the restriction; feature-level access checks
    must be integrated separately.
    """
    require_manage_moderation(moderator)

    report = (
        ModerationReport.objects
        .select_for_update()
        .get(pk=report_id)
    )

    _validate_assigned_report(
        report=report,
        moderator=moderator,
        target_type=ModerationReport.TargetType.USER,
    )

    reason = _validate_enforcement_reason(reason)

    valid_types = {
        choice.value
        for choice in AccountRestriction.RestrictionType
    }

    if restriction_type not in valid_types:
        raise ValidationError(
            "Invalid account restriction type."
        )

    target = (
        User.objects
        .select_for_update()
        .filter(pk=report.target_id)
        .first()
    )

    if target is None:
        raise ValidationError(
            "The reported developer account no longer exists."
        )

    if not target.is_active:
        raise ValidationError(
            "The reported developer account is inactive."
        )

    if target.pk == moderator.pk:
        raise PermissionDenied(
            "Moderators cannot restrict their own accounts."
        )

    if target.is_superuser:
        raise PermissionDenied(
            "Superuser accounts cannot be restricted through moderation."
        )

    now = timezone.now()

    if expires_at is not None:
        if (
            not isinstance(expires_at, datetime)
            or timezone.is_naive(expires_at)
        ):
            raise ValidationError(
                "Expiry must be a timezone-aware datetime."
            )

        if expires_at <= now:
            raise ValidationError(
                "Restriction expiry must be in the future."
            )

    existing_restriction = (
        AccountRestriction.objects
        .filter(
            user=target,
            restriction_type=restriction_type,
            revoked_at__isnull=True,
        )
        .filter(
            models.Q(expires_at__isnull=True)
            | models.Q(expires_at__gt=now)
        )
        .exists()
    )

    if existing_restriction:
        raise ValidationError(
            "This developer already has an active restriction of this type."
        )

    restriction = AccountRestriction(
        user=target,
        restriction_type=restriction_type,
        reason=reason,
        issued_by=moderator,
        issued_at=now,
        expires_at=expires_at,
    )

    restriction.full_clean()
    restriction.save()

    action = ModerationAction.objects.create(
        report=report,
        moderator=moderator,
        action_type=ModerationAction.ActionType.RESTRICT_ACCOUNT,
        reason=reason,
    )

    ModerationAuditLog.objects.create(
        actor=moderator,
        report=report,
        event_type="ACCOUNT_RESTRICTED",
        details={
            "restriction_id": restriction.pk,
            "user_id": target.pk,
            "restriction_type": restriction_type,
            "action_id": action.pk,
            "moderator_id": moderator.pk,
            "reason": reason,
            "expires_at": (
                expires_at.isoformat()
                if expires_at is not None
                else None
            ),
        },
    )

    return restriction
