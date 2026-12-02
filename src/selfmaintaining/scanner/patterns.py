"""Regex builders shared by the impact scanner and the fixer."""

from __future__ import annotations

import re

from selfmaintaining.models import BreakingChange, ChangeType
from selfmaintaining.scanner.base_url import base_url_patterns

_PARAM_SEGMENT = r"(?:\{[^}/]*\}|\$\{[^}/]*\})"
_AUTH_HEADER_RE = re.compile(r"apiKey\((?:header|query|cookie):([^)]+)\)")


def path_regex(path: str) -> re.Pattern[str]:
    """Match an endpoint path as written in code.

    `/payments/{id}` matches `/payments/{payment_id}` (f-string) and `/payments/${id}` (JS
    template). The match must not run on into a longer path, so `/payments` does not match
    `/payments/{id}/refund`.
    """
    segments = [s for s in path.strip("/").split("/") if s]
    parts = [
        _PARAM_SEGMENT if (s.startswith("{") and s.endswith("}")) else re.escape(s)
        for s in segments
    ]
    return re.compile("/" + "/".join(parts) + r"(?![\w/{$-])")


def field_regex(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


def auth_header(change: BreakingChange) -> str | None:
    """Header/query/cookie name of a removed or changed apiKey scheme, if any."""
    match = _AUTH_HEADER_RE.search(change.old_value or "")
    return match.group(1) if match else None


def patterns_for(change: BreakingChange) -> list[re.Pattern[str]]:
    """Regexes whose presence in a source line means that line may be affected by `change`."""
    match change.change_type:
        case ChangeType.SERVER_BASE_URL_CHANGED:
            return base_url_patterns(change.old_value or "/")
        case ChangeType.ENDPOINT_REMOVED | ChangeType.PARAM_BECAME_REQUIRED:
            return [path_regex(change.path)]
        case ChangeType.FIELD_RENAMED:
            return [field_regex(change.old_name or change.field or "")]
        case ChangeType.FIELD_REMOVED | ChangeType.TYPE_CHANGED:
            return [field_regex(change.field or "")] if change.field else []
        case ChangeType.AUTH_CHANGED:
            header = auth_header(change)
            return [re.compile(re.escape(header), re.IGNORECASE)] if header else []
    return []


def comment_start(line: str, suffix: str) -> int:
    """Index where a trailing comment begins (outside string literals), or len(line)."""
    quote: str | None = None
    i = 0
    marker = "#" if suffix == ".py" else "//"
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif line.startswith(marker, i):
            return i
        i += 1
    return len(line)
