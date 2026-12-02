"""Server base URL extraction and breaking-change detection (Requirement 10)."""

from __future__ import annotations

from typing import Any

from selfmaintaining.models import BreakingChange, ChangeType, Severity

DEFAULT_SERVER_BASE_URL = "/"


def extract_server_base_url(document: dict[str, Any]) -> str:
    """First entry of the top-level `servers` field, or the OpenAPI default `/`.

    A trailing slash is dropped so that `.../v1` and `.../v1/` compare equal.
    """
    servers = document.get("servers")
    first = servers[0] if isinstance(servers, list) and servers else None
    url = first.get("url") if isinstance(first, dict) else None
    return str(url or "").rstrip("/") or DEFAULT_SERVER_BASE_URL


def diff_server_base_url(v1: dict[str, Any], v2: dict[str, Any]) -> list[BreakingChange]:
    """One critical change when the base URL differs, otherwise nothing."""
    old, new = extract_server_base_url(v1), extract_server_base_url(v2)
    if old == new:
        return []
    return [
        BreakingChange(
            ChangeType.SERVER_BASE_URL_CHANGED,
            Severity.CRITICAL,
            old_value=old,
            new_value=new,
        )
    ]
