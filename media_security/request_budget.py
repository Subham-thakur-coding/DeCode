from datetime import UTC

from django.db import transaction
from django.utils import timezone

from .models import MediaRequestBudget


CLASS_A = "CLASS_A"
CLASS_B = "CLASS_B"

MONTHLY_CLASS_A_LIMIT = 100_000
MONTHLY_CLASS_B_LIMIT = 1_000_000

CLASS_B_CLEANUP_RESERVE = 10_000

MAX_UNITS_PER_CONSUMPTION = 100

UPLOAD_REQUEST_UNITS = 3
SIGNED_URL_REQUEST_UNITS = 1
CLEANUP_CONFIRMATION_UNITS = 3


class MediaRequestBudgetExceeded(Exception):

    pass


def current_budget_month():

    now = timezone.now()

    if timezone.is_naive(now):

        raise RuntimeError(
            "Timezone-aware budget accounting is required."
        )

    return now.astimezone(UTC).date().replace(day=1)


def validate_consumption(category, units):

    if category not in (CLASS_A, CLASS_B):

        raise ValueError(
            "Invalid media request category."
        )

    if (
        type(units) is not int
        or not 1 <= units <= MAX_UNITS_PER_CONSUMPTION
    ):

        raise ValueError(
            "Invalid media request units."
        )


def consume_request_budget(
    category,
    *,
    units=1,
    cleanup=False,
):

    validate_consumption(category, units)

    if type(cleanup) is not bool:

        raise ValueError(
            "Invalid cleanup flag."
        )

    if cleanup and category != CLASS_B:

        raise ValueError(
            "Cleanup allowance requires Class B."
        )

    if (
        transaction.get_connection().in_atomic_block
        or not transaction.get_autocommit()
    ):

        raise RuntimeError(
            "Request budget consumption requires autocommit."
        )

    with transaction.atomic():

        month = current_budget_month()

        budget, _ = (
            MediaRequestBudget.objects
            .select_for_update()
            .get_or_create(month=month)
        )

        if category == CLASS_A:

            field = "class_a_units"
            limit = MONTHLY_CLASS_A_LIMIT

        else:

            field = "class_b_units"

            limit = MONTHLY_CLASS_B_LIMIT

            if not cleanup:

                limit -= CLASS_B_CLEANUP_RESERVE

        consumed = getattr(budget, field)

        if consumed + units > limit:

            raise MediaRequestBudgetExceeded(
                "Media request budget temporarily exhausted."
            )

        setattr(
            budget,
            field,
            consumed + units,
        )

        budget.save(
            update_fields=[
                field,
                "updated_at",
            ]
        )

        return {
            "month": month,
            "category": category,
            "consumed": consumed + units,
            "remaining": limit - consumed - units,
            "limit": limit,
        }


def reserve_upload_requests():

    return consume_request_budget(
        CLASS_A,
        units=UPLOAD_REQUEST_UNITS,
    )


def reserve_signed_url_request():

    return consume_request_budget(
        CLASS_B,
        units=SIGNED_URL_REQUEST_UNITS,
    )


def reserve_cleanup_requests():

    return consume_request_budget(
        CLASS_B,
        units=CLEANUP_CONFIRMATION_UNITS,
        cleanup=True,
    )


def inspect_request_budget():

    month = current_budget_month()

    budget = MediaRequestBudget.objects.filter(
        month=month
    ).first()

    class_a = budget.class_a_units if budget else 0
    class_b = budget.class_b_units if budget else 0

    return {
        "month": month,
        "class_a_used": class_a,
        "class_a_limit": MONTHLY_CLASS_A_LIMIT,
        "class_a_remaining": max(
            0,
            MONTHLY_CLASS_A_LIMIT - class_a,
        ),
        "class_b_used": class_b,
        "class_b_limit": MONTHLY_CLASS_B_LIMIT,
        "class_b_remaining": max(
            0,
            MONTHLY_CLASS_B_LIMIT - class_b,
        ),
        "class_b_normal_remaining": max(
            0,
            MONTHLY_CLASS_B_LIMIT
            - CLASS_B_CLEANUP_RESERVE
            - class_b,
        ),
        "class_b_cleanup_reserve": (
            CLASS_B_CLEANUP_RESERVE
        ),
    }
