"""Load and validate OpenAPI 3.x documents from a file path or an http(s) URL."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import yaml

from selfmaintaining.errors import (
    SpecFetchError,
    SpecFormatError,
    SpecLocationError,
    SpecVersionError,
)
from selfmaintaining.models import Spec

MAX_BYTES = 50 * 1024 * 1024
FETCH_TIMEOUT_S = 10.0
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?")


def _read_url(url: str) -> str:
    try:
        resp = httpx.get(url, timeout=FETCH_TIMEOUT_S, follow_redirects=True)
    except httpx.TimeoutException as exc:
        raise SpecFetchError(url, f"no response within {FETCH_TIMEOUT_S:.0f}s") from exc
    except httpx.HTTPError as exc:
        raise SpecFetchError(url, f"connection error: {exc}") from exc
    if resp.status_code >= 400:
        raise SpecFetchError(url, f"HTTP status {resp.status_code}")
    if len(resp.content) > MAX_BYTES:
        raise SpecFetchError(url, "document larger than 50 MB")
    return resp.text


def _read_file(location: str) -> str:
    path = Path(location).expanduser()
    if not path.is_file():
        raise SpecLocationError(location, "file does not exist")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise SpecLocationError(location, "document larger than 50 MB")
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecLocationError(location, f"unreadable: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise SpecFormatError(location, f"not UTF-8 text: {exc.reason}") from exc


def _parse(location: str, text: str) -> dict[str, Any]:
    try:
        doc: Any = json.loads(text)
    except json.JSONDecodeError:
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise SpecFormatError(location, f"invalid YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise SpecFormatError(location, "top level of the document is not an object")
    return doc


def _check_version(location: str, doc: dict[str, Any]) -> None:
    raw = doc.get("openapi")
    if raw is None:
        raise SpecVersionError(location, None)
    match = _VERSION_RE.match(str(raw))
    if not match or int(match.group(1)) < 3:
        raise SpecVersionError(location, str(raw))


def load_spec(location: str | None, which: str | None = None) -> Spec:
    """Load one spec.

    Raises SpecLocationError, SpecFormatError, SpecVersionError or SpecFetchError.
    """
    if location is None or not str(location).strip():
        raise SpecLocationError(location, "location is missing or empty", which=which)
    location = str(location).strip()
    is_url = location.lower().startswith(("http://", "https://"))
    text = _read_url(location) if is_url else _read_file(location)
    doc = _parse(location, text)
    _check_version(location, doc)
    return Spec(location=location, document=doc)


def load_specs(v1: str | None, v2: str | None) -> tuple[Spec, Spec]:
    """Load both specs; a missing location is reported before the other is touched."""
    for value, which in ((v1, "spec v1"), (v2, "spec v2")):
        if value is None or not str(value).strip():
            raise SpecLocationError(value, "location is missing or empty", which=which)
    return load_spec(v1, "spec v1"), load_spec(v2, "spec v2")
