import time

from django.db import DatabaseError, transaction

from .klipy import KlipyUnavailable
from .models import GifRateCounter


USER_REQUEST_LIMIT = 6
GLOBAL_REQUEST_LIMIT = 60

GLOBAL_KEY = "klipy:global"


class GifRateLimitExceeded(Exception):
    pass


def get_locked_counter(key):

    counter, _ = (
        GifRateCounter.objects
        .select_for_update()
        .get_or_create(key=key)
    )

    return counter


def effective_count(counter, window):

    if counter.window > window:

        raise KlipyUnavailable(
            "GIF search is temporarily unavailable."
        )

    if counter.window == window:
        return counter.count

    return 0


def consume_request_budget(user):
    """Atomically consume one user and global request unit."""

    if (
        not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
        or user.pk is None
    ):

        raise KlipyUnavailable(
            "GIF search is temporarily unavailable."
        )

    user_key = f"klipy:user:{user.pk}"

    if len(user_key) > 100:

        raise KlipyUnavailable(
            "GIF search is temporarily unavailable."
        )

    try:

        connection = transaction.get_connection()

        if (
            connection.in_atomic_block
            or not connection.get_autocommit()
        ):

            raise KlipyUnavailable(
                "GIF search is temporarily unavailable."
            )

        with transaction.atomic():

            # All callers acquire locks in the same order.
            global_counter = get_locked_counter(
                GLOBAL_KEY
            )

            user_counter = get_locked_counter(
                user_key
            )

            # Calculate windows after acquiring both locks.
            now = int(time.time())

            minute = now // 60
            hour = now // 3600

            global_count = effective_count(
                global_counter,
                hour,
            )

            user_count = effective_count(
                user_counter,
                minute,
            )

            if (
                global_count >= GLOBAL_REQUEST_LIMIT
                or user_count >= USER_REQUEST_LIMIT
            ):

                raise GifRateLimitExceeded()

            global_counter.window = hour
            global_counter.count = global_count + 1

            global_counter.save(
                update_fields=[
                    "window",
                    "count",
                    "updated_at",
                ]
            )

            user_counter.window = minute
            user_counter.count = user_count + 1

            user_counter.save(
                update_fields=[
                    "window",
                    "count",
                    "updated_at",
                ]
            )

    except (DatabaseError, RuntimeError, OverflowError):

        raise KlipyUnavailable(
            "GIF search is temporarily unavailable."
        ) from None
