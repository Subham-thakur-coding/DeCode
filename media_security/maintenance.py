import logging

from chat.media_recovery import recover_chat_orphans
from community.media_recovery import recover_community_orphans

from .interrupted_uploads import inspect_interrupted_uploads
from .lifecycle import require_autocommit
from .recovery import recover_pending_cleanup


logger = logging.getLogger(__name__)

DEFAULT_MEDIA_BATCH_LIMIT = 10
MAX_MEDIA_BATCH_LIMIT = 25


def process_media_maintenance(
    *,
    limit=DEFAULT_MEDIA_BATCH_LIMIT,
    execute=False,
):

    if type(limit) is not int or not 1 <= limit <= MAX_MEDIA_BATCH_LIMIT:

        raise ValueError(
            "Media maintenance limit must be between 1 and 25."
        )

    if type(execute) is not bool:

        raise ValueError(
            "Execution flag must be boolean."
        )

    require_autocommit()

    result = {
        "executed": execute,
        "errors": [],
        "batches": {},
    }

    operations = (
        (
            "chat_orphans",
            recover_chat_orphans,
            {"limit": limit, "execute": execute},
        ),
        (
            "community_orphans",
            recover_community_orphans,
            {"limit": limit, "execute": execute},
        ),
        (
            "pending_cleanup",
            recover_pending_cleanup,
            {"limit": limit, "execute": execute},
        ),
        (
            "interrupted_uploads",
            inspect_interrupted_uploads,
            {"limit": limit},
        ),
    )

    for name, operation, arguments in operations:

        try:

            outcome = operation(**arguments)

            # Never expose reservation identifiers,
            # object keys or credentials in scheduler logs.

            result["batches"][name] = {
                key: value
                for key, value in outcome.items()
                if type(value) in (int, bool)
            }

        except Exception:

            logger.error(
                "Media maintenance failed: %s "
                "(details redacted)",
                name,
            )

            result["errors"].append(name)

    return result
