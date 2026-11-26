
"""Explicit JSON nesting protection."""

import json


MAX_JSON_DEPTH = 32


def validate_json_depth(text):

    if not isinstance(text, str):
        raise ValueError("JSON text is required.")

    depth = 0
    in_string = False
    escaped = False

    for character in text:

        if in_string:

            if escaped:
                escaped = False

            elif character == "\\":
                escaped = True

            elif character == '"':
                in_string = False

            continue

        if character == '"':
            in_string = True

        elif character in "[{":

            depth += 1

            if depth > MAX_JSON_DEPTH:
                raise ValueError(
                    "JSON nesting limit exceeded."
                )

        elif character in "]}":

            depth -= 1

            if depth < 0:
                raise ValueError(
                    "Invalid JSON structure."
                )

    if depth != 0 or in_string:
        raise ValueError(
            "Incomplete JSON structure."
        )


def loads_bounded_json(payload):

    if isinstance(payload, bytes):

        payload = payload.decode(
            "utf-8-sig",
            errors="strict",
        )

    if not isinstance(payload, str):
        raise ValueError(
            "Invalid JSON payload."
        )

    validate_json_depth(payload)

    return json.loads(payload)
