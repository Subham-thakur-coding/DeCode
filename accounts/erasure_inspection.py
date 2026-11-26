from django.contrib.auth import get_user_model

from community.models import GifRateCounter
from media_security.models import MediaReservation
from media_security.quotas import storage_usage


def inspect_account_erasure(*, user_id):
    if type(user_id) is not int or not 1 <= user_id <= 9223372036854775807:
        raise ValueError("Invalid account identifier.")

    User = get_user_model()

    user = User.objects.get(pk=user_id)

    reservations = MediaReservation.objects.filter(
        owner_id=user.pk,
    )

    states = {
        state: reservations.filter(state=state).count()
        for state in MediaReservation.State.values
    }

    return {
        "user_id": user.pk,
        "active": user.is_active,
        "privileged": user.is_staff or user.is_superuser,
        "reservation_states": states,
        "retained_bytes": storage_usage(owner=user),
        "uncertain_uploads": reservations.filter(
            state=MediaReservation.State.RESERVED,
            upload_attempted_at__isnull=False,
        ).count(),
        "gif_counter_present": GifRateCounter.objects.filter(
            key=f"klipy:user:{user.pk}",
        ).exists(),
        "automatic_erasure_authorized": False,
        "manual_dependency_review_required": True,
    }
