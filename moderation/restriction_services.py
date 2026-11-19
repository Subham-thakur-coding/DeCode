
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from moderation.models import AccountRestriction


VALID_FEATURES = {
    AccountRestriction.RestrictionType.PLATFORM,
    AccountRestriction.RestrictionType.COMMUNITY,
    AccountRestriction.RestrictionType.CHAT,
    AccountRestriction.RestrictionType.PROJECTS,
}


def get_active_restrictions(user):
    """
    Return currently active moderation restrictions.

    Revoked and expired restrictions are excluded.
    """
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "pk", None)
    ):
        return AccountRestriction.objects.none()

    now = timezone.now()

    return AccountRestriction.objects.filter(
        user_id=user.pk,
        revoked_at__isnull=True,
    ).filter(
        Q(expires_at__isnull=True)
        | Q(expires_at__gt=now)
    )


def is_feature_restricted(user, feature):
    """
    Check whether a feature is blocked for this user.

    PLATFORM restrictions override all feature-specific access.
    """
    if feature not in VALID_FEATURES:
        raise ValueError("Unknown moderation restriction feature.")

    active = get_active_restrictions(user)

    if feature == AccountRestriction.RestrictionType.PLATFORM:
        return active.filter(
            restriction_type=(
                AccountRestriction.RestrictionType.PLATFORM
            )
        ).exists()

    return active.filter(
        restriction_type__in=[
            AccountRestriction.RestrictionType.PLATFORM,
            feature,
        ]
    ).exists()


def require_feature_access(user, feature):
    """
    Enforce moderation restrictions on protected operations.

    This function does not replace existing authentication,
    connection, ownership, or membership checks.
    """
    if is_feature_restricted(user, feature):
        raise ValidationError(
            "Your account is currently restricted from "
            "performing this action."
        )
