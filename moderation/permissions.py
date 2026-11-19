
from django.core.exceptions import PermissionDenied


MODERATOR_GROUP_NAME = "DeCode Moderators"

REVIEW_PERMISSION = "moderation.review_reports"
MANAGE_PERMISSION = "moderation.manage_moderation"
AUDIT_PERMISSION = "moderation.view_moderation_audit"


def is_active_authenticated_user(user):
    """
    Return True only for authenticated, active users.
    """
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
    )


def is_superuser(user):
    """
    Only active, authenticated superusers qualify.
    """
    return (
        is_active_authenticated_user(user)
        and bool(getattr(user, "is_superuser", False))
    )


def has_moderation_permission(user, permission):
    """
    Require an active user with the requested Django
    permission, or an active superuser.

    is_staff alone never grants moderation access.
    """
    if not is_active_authenticated_user(user):
        return False

    if is_superuser(user):
        return True

    return bool(user.has_perm(permission))


def can_review_reports(user):
    return has_moderation_permission(
        user,
        REVIEW_PERMISSION,
    )


def can_manage_moderation(user):
    return has_moderation_permission(
        user,
        MANAGE_PERMISSION,
    )


def can_view_moderation_audit(user):
    return has_moderation_permission(
        user,
        AUDIT_PERMISSION,
    )


def can_manage_moderator_roles(user):
    """
    Moderator role assignment is superuser-only.
    """
    return is_superuser(user)


def can_review_report(user, report):
    """
    A reviewer cannot review their own report.
    """
    return (
        can_review_reports(user)
        and report is not None
        and user.pk != report.reporter_id
    )


def require_review_reports(user):
    if not can_review_reports(user):
        raise PermissionDenied(
            "You are not authorized to review reports."
        )


def require_manage_moderation(user):
    if not can_manage_moderation(user):
        raise PermissionDenied(
            "You are not authorized to perform moderation actions."
        )


def require_view_moderation_audit(user):
    if not can_view_moderation_audit(user):
        raise PermissionDenied(
            "You are not authorized to view moderation audit history."
        )


def require_manage_moderator_roles(user):
    if not can_manage_moderator_roles(user):
        raise PermissionDenied(
            "Only superusers may manage moderator roles."
        )


def require_review_report(user, report):
    if not can_review_report(user, report):
        raise PermissionDenied(
            "You are not authorized to review this report."
        )
