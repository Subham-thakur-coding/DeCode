import hashlib
import hmac
import time
import os
import re

from urllib.parse import urlsplit

import requests

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError

from security.bounded_json import loads_bounded_json

from .gif_policy import validate_gif_url


API_ROOT = "https://api.klipy.com/api/v1"
CDN_HOST = "static.klipy.com"

RESULT_LIMIT = 8
MAX_RESPONSE_BYTES = 1_000_000
MAX_RESPONSE_ELAPSED_SECONDS = 20
MAX_QUERY_LENGTH = 80

TOKEN_SALT = "decode.community.klipy.selection.v1"
TOKEN_MAX_AGE = 900


class KlipyUnavailable(Exception):
    pass


def get_api_key():
    key = os.environ.get("DECODE_KLIPY_API_KEY", "").strip()

    if not re.fullmatch(r"[A-Za-z0-9._~-]{8,256}", key):
        raise KlipyUnavailable(
            "GIF search is currently unavailable."
        )

    return key


def validate_klipy_url(value):
    validate_gif_url(value)

    if urlsplit(value).netloc != CDN_HOST:
        raise ValidationError("Invalid KLIPY GIF URL.")

    return value


def customer_identifier(user):
    if (
        not user.is_authenticated
        or not user.is_active
        or user.pk is None
    ):
        raise ValidationError("Authentication required.")

    return hmac.new(
        str(settings.SECRET_KEY).encode("utf-8"),
        f"decode-klipy:{user.pk}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def issue_selection_token(*, user, gif_url):
    validate_klipy_url(gif_url)

    return signing.dumps(
        {
            "user": str(user.pk),
            "url": gif_url,
        },
        salt=TOKEN_SALT,
    )


def verify_selection_token(*, user, gif_url, token):
    validate_klipy_url(gif_url)

    if not isinstance(token, str) or not 0 < len(token) <= 4096:
        raise ValidationError("Invalid GIF selection.")

    try:
        payload = signing.loads(
            token,
            salt=TOKEN_SALT,
            max_age=TOKEN_MAX_AGE,
        )

    except signing.BadSignature:
        raise ValidationError(
            "GIF selection expired or invalid. Select it again."
        ) from None

    if payload != {
        "user": str(user.pk),
        "url": gif_url,
    }:
        raise ValidationError("Invalid GIF selection.")

    return gif_url


def extract_variant(item, sizes):
    variants = item.get("file")

    if not isinstance(variants, dict):
        return None

    for size in sizes:
        variant = variants.get(size)

        if not isinstance(variant, dict):
            continue

        gif = variant.get("gif")

        if not isinstance(gif, dict):
            continue

        url = gif.get("url")

        try:
            return validate_klipy_url(url)

        except ValidationError:
            continue

    return None


def normalize_results(*, payload, user):
    if not isinstance(payload, dict):
        raise KlipyUnavailable("Invalid GIF provider response.")

    if payload.get("result") is not True:
        raise KlipyUnavailable("GIF provider unavailable.")

    data = payload.get("data")

    if not isinstance(data, dict):
        raise KlipyUnavailable("Invalid GIF provider response.")

    items = data.get("data")

    if not isinstance(items, list):
        raise KlipyUnavailable("Invalid GIF provider response.")

    results = []
    seen = set()

    for item in items[:RESULT_LIMIT]:
        if not isinstance(item, dict):
            continue

        preview = extract_variant(
            item,
            ("xs", "sm", "md", "hd"),
        )

        gif_url = extract_variant(
            item,
            ("md", "sm", "xs", "hd"),
        )

        if not preview or not gif_url or gif_url in seen:
            continue

        seen.add(gif_url)

        title = item.get("title")

        if not isinstance(title, str):
            title = "GIF"

        results.append({
            "title": title.strip()[:120] or "GIF",
            "preview_url": preview,
            "gif_url": gif_url,
            "selection_token": issue_selection_token(
                user=user,
                gif_url=gif_url,
            ),
        })

    return results


def fetch_gifs(*, user, mode="trending", query=""):
    if mode not in {"trending", "search"}:
        raise ValidationError("Invalid GIF search mode.")

    if not isinstance(query, str):
        raise ValidationError("Invalid GIF search query.")

    query = query.strip()

    if len(query) > MAX_QUERY_LENGTH:
        raise ValidationError("GIF search query is too long.")

    if any(ord(character) < 32 for character in query):
        raise ValidationError("Invalid GIF search query.")

    if mode == "search" and not query:
        raise ValidationError("Enter a GIF search term.")

    if mode == "trending" and query:
        raise ValidationError("Invalid trending request.")

    customer_id = customer_identifier(user)
    key = get_api_key()

    params = {
        "page": 1,
        "per_page": RESULT_LIMIT,
        "customer_id": customer_id,
        "locale": "IN",
        "content_filter": "high",
        "format_filter": "gif",
    }

    if mode == "search":
        params["q"] = query

    started = time.monotonic()

    try:
        with requests.get(
            f"{API_ROOT}/{key}/gifs/{mode}",
            params=params,
            timeout=(5, 10),
            allow_redirects=False,
            stream=True,
            headers={"Accept": "application/json"},
        ) as response:

            if (
                time.monotonic() - started
                > MAX_RESPONSE_ELAPSED_SECONDS
            ):
                raise KlipyUnavailable(
                    "GIF provider response timed out."
                )

            if response.status_code != 200:
                raise KlipyUnavailable(
                    "GIF provider is currently unavailable."
                )

            content_type = response.headers.get(
                "Content-Type", ""
            ).split(";", 1)[0].strip().lower()

            if content_type != "application/json":
                raise KlipyUnavailable(
                    "Invalid GIF provider response."
                )

            body = bytearray()

            for chunk in response.iter_content(
                chunk_size=16384
            ):
                if (
                    time.monotonic() - started
                    > MAX_RESPONSE_ELAPSED_SECONDS
                ):
                    raise KlipyUnavailable(
                        "GIF provider response timed out."
                    )

                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise KlipyUnavailable(
                        "GIF provider response is too large."
                    )

                body.extend(chunk)

            if (
                time.monotonic() - started
                > MAX_RESPONSE_ELAPSED_SECONDS
            ):
                raise KlipyUnavailable(
                    "GIF provider response timed out."
                )

            payload = loads_bounded_json(bytes(body))

    except (
        requests.RequestException,
        ValueError,
        UnicodeError,
        RecursionError,
    ):
        raise KlipyUnavailable(
            "GIF provider is currently unavailable."
        ) from None

    return normalize_results(
        payload=payload,
        user=user,
    )
