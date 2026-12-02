"""Patterns for references to an old server base URL (Requirement 10.2)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_VERSION_SEGMENT = re.compile(r"(/v\d[\w.]*)$")


def is_literal_url(url: str) -> bool:
    """An absolute http(s) URL with no `{variables}`: the only kind that is safe to rewrite."""
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc) and "{" not in url


def extract_version_segment(url: str) -> str | None:
    """Trailing version path segment such as `/v1` or `/v2.1`, if there is one."""
    match = _VERSION_SEGMENT.search(urlsplit(url).path)
    return match.group(1) if match else None


def url_regex(url: str) -> re.Pattern[str]:
    """The URL itself, not a longer look-alike (`/v1` must not match `/v10` or `/v1.5`)."""
    return re.compile(re.escape(url) + r"(?![\w-]|\.\w)")


def segment_regex(segment: str) -> re.Pattern[str]:
    return re.compile(re.escape(segment) + r"(?![\w-]|\.\w)")


def base_url_patterns(old_url: str) -> list[re.Pattern[str]]:
    """Nothing for the default `/`, which would match almost every line."""
    if old_url == "/":
        return []
    patterns = [url_regex(old_url)]
    segment = extract_version_segment(old_url)
    if segment:
        patterns.append(segment_regex(segment))
    return patterns
