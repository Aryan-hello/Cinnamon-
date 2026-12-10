"""Small, dependency-free helpers for safe Discord startup retries.

Discord controls rate limits dynamically. These helpers inspect response
metadata instead of hard-coding per-route quotas, and avoid retrying invalid
4xx requests that can contribute to IP-level restrictions.
"""
from __future__ import annotations

import json
import math


def _response_headers(exc):
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        headers = getattr(exc, "headers", None)
    return headers or {}


def _header(headers, name):
    try:
        value = headers.get(name)
        if value is None:
            value = headers.get(name.lower())
        return value
    except (AttributeError, TypeError):
        return None


def discord_retry_delay(exc, *, default=1800, max_delay=86400):
    """Return a conservative delay using Discord's Retry-After metadata.

    Discord's normal 429 responses provide Retry-After and/or retry_after.
    Cloudflare temporary blocks may instead return plain text without either;
    those receive a longer fallback pause to avoid repeatedly probing the API.
    """
    headers = _response_headers(exc)
    body = getattr(exc, "text", "")
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    payload = body if isinstance(body, dict) else {}
    if not payload and isinstance(body, str):
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                payload = parsed
        except (TypeError, ValueError):
            pass

    candidates = (
        _header(headers, "Retry-After"),
        payload.get("retry_after"),
        _header(headers, "X-RateLimit-Reset-After"),
    )
    delay = None
    for candidate in candidates:
        try:
            parsed = float(candidate)
        except (TypeError, ValueError):
            continue
        if math.isfinite(parsed) and parsed >= 0:
            delay = parsed
            break

    text = str(body).casefold()
    cloudflare_block = any(marker in text for marker in (
        "blocked from accessing our api",
        "temporarily blocked",
        "cloudflare",
        "exceeding global rate limits",
    ))
    if delay is None:
        delay = max(float(default), 3600.0) if cloudflare_block else float(default)

    return min(max(1, math.ceil(delay) + 1), max(1, int(max_delay)))


def is_permanent_discord_http_error(exc):
    """Whether retrying this HTTP error unchanged would be unsafe or pointless."""
    try:
        status = int(getattr(exc, "status", 0) or 0)
    except (TypeError, ValueError):
        return False
    return 400 <= status < 500 and status != 429
