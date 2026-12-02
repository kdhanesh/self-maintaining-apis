"""Deterministic server base URL rewrite rule (Requirements 10.3 and 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from selfmaintaining.scanner.base_url import (
    extract_version_segment,
    is_literal_url,
    segment_regex,
    url_regex,
)


@dataclass(frozen=True)
class SkippedLine:
    line: int  # 1-based
    matched: str
    reason: str


def rewrite_base_url(
    content: str, old_url: str, new_url: str
) -> tuple[str, list[int], list[SkippedLine]]:
    """Return the new content, the rewritten line numbers and the lines left alone.

    The full old URL is always replaced, string literals included. A lone version segment is
    replaced only when the same line also names the old host; otherwise it may belong to
    something else, so it is reported instead.
    """
    if not (is_literal_url(old_url) and is_literal_url(new_url)):
        return content, [], []
    old_segment = extract_version_segment(old_url)
    new_segment = extract_version_segment(new_url)
    host = urlsplit(old_url).netloc
    full = url_regex(old_url)
    lone = segment_regex(old_segment) if old_segment else None

    lines = content.splitlines(keepends=True)
    rewritten: list[int] = []
    skipped: list[SkippedLine] = []
    for index, line in enumerate(lines):
        number = index + 1
        if full.search(line):
            lines[index] = full.sub(lambda _: new_url, line)
            rewritten.append(number)
            continue
        if lone is None or old_segment is None or not lone.search(line):
            continue
        if host not in line:
            reason = "cannot tell whether it belongs to this API"
        elif new_segment is None:
            reason = "the new base URL has no version segment"
        else:
            lines[index] = lone.sub(lambda _: new_segment, line)
            rewritten.append(number)
            continue
        skipped.append(SkippedLine(number, old_segment, reason))
    return "".join(lines), rewritten, skipped
