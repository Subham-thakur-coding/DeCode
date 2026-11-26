from django.db import DatabaseError

from .exceptions import MediaStorageError
from .request_budget import (
    MediaRequestBudgetExceeded,
    reserve_cleanup_requests,
    reserve_signed_url_request,
    reserve_upload_requests,
)


def enforce_budget(operation):

    try:

        return operation()

    except MediaRequestBudgetExceeded as exc:

        raise MediaStorageError(
            "Media request capacity temporarily exhausted."
        ) from exc

    except (DatabaseError, RuntimeError) as exc:

        raise MediaStorageError(
            "Media request capacity verification unavailable."
        ) from exc


def authorize_upload_request():

    return enforce_budget(
        reserve_upload_requests
    )


def authorize_cleanup_request():

    return enforce_budget(
        reserve_cleanup_requests
    )


def authorize_signed_url_request():

    return enforce_budget(
        reserve_signed_url_request
    )
