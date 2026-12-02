"""Shared frozen dataclasses for every pipeline stage."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class ChangeType(StrEnum):
    ENDPOINT_REMOVED = "endpoint-removed"
    FIELD_REMOVED = "field-removed"
    FIELD_RENAMED = "field-renamed"
    TYPE_CHANGED = "type-changed"
    PARAM_BECAME_REQUIRED = "parameter-became-required"
    AUTH_CHANGED = "auth-changed"
    SERVER_BASE_URL_CHANGED = "server-base-url-changed"


@dataclass(frozen=True)
class Spec:
    location: str
    document: dict[str, Any]


@dataclass(frozen=True)
class BreakingChange:
    change_type: ChangeType
    severity: Severity
    path: str = ""  # endpoint path; "" for auth changes
    method: str = ""  # upper-case HTTP method; "" for auth changes
    field: str | None = None  # field / parameter / scheme name
    location: str | None = None  # "request" | "response" | "parameter" | None
    old_name: str | None = None
    new_name: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    replacement: str | None = None

    @property
    def ref(self) -> str:
        """Stable identity used to link impacts, edits and report entries."""
        endpoint = f"{self.method} {self.path}"
        return f"{self.change_type.value}|{endpoint}|{self.location or ''}|{self.field or ''}"

    @property
    def group_key(self) -> tuple[str | None, ...]:
        """Identity for "the same breaking change seen on several endpoints".

        Body and parameter-type fixes are the same rewrite whichever endpoint reported them;
        removed endpoints and newly-required parameters are specific to one endpoint.
        """
        if self.change_type in (ChangeType.ENDPOINT_REMOVED, ChangeType.PARAM_BECAME_REQUIRED):
            return (self.change_type.value, self.method, self.path, self.field)
        return (
            self.change_type.value,
            self.location,
            self.field,
            self.old_name,
            self.new_name,
            self.old_value,
            self.new_value,
        )

    @property
    def sort_key(self) -> tuple[str, str, str, str, str]:
        return (
            self.path,
            self.method,
            self.location or "",
            self.field or "",
            self.change_type.value,
        )

    def describe(self, multi_endpoint: bool = False) -> str:
        where = "several endpoints" if multi_endpoint else f"{self.method} {self.path}".strip()
        match self.change_type:
            case ChangeType.ENDPOINT_REMOVED:
                return f"Endpoint removed: {where}"
            case ChangeType.FIELD_REMOVED:
                return f"Field '{self.field}' removed from {self.location} of {where}"
            case ChangeType.FIELD_RENAMED:
                return (
                    f"Field renamed in {self.location} of {where}: "
                    f"'{self.old_name}' -> '{self.new_name}'"
                )
            case ChangeType.TYPE_CHANGED:
                return (
                    f"Type of '{self.field}' ({self.location}) changed in {where}: "
                    f"{self.old_value} -> {self.new_value}"
                )
            case ChangeType.PARAM_BECAME_REQUIRED:
                return f"Parameter '{self.field}' is now required for {where}"
            case ChangeType.SERVER_BASE_URL_CHANGED:
                return f"Server base URL changed: {self.old_value} -> {self.new_value}"
            case ChangeType.AUTH_CHANGED:
                return (
                    f"Authentication scheme '{self.field}' changed: "
                    f"{self.old_value or 'absent'} -> {self.new_value or 'absent'}"
                )
        return where


@dataclass(frozen=True)
class Match:
    line: int  # 1-based
    text: str


@dataclass(frozen=True)
class Impact:
    file_path: str  # relative to the repo root, POSIX separators
    first_line: int
    match_count: int
    matches: tuple[Match, ...]
    change_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Edit:
    file_path: str
    old_text: str
    new_text: str
    rule: str  # rename | type-adapt | param-insert | auth-swap | base-url | llm
    change_ref: str
    manual_review: bool = False
    note: str = ""


@dataclass(frozen=True)
class UnfixableChange:
    change_ref: str
    file_path: str | None
    line_range: tuple[int, int] | None
    reason: str


@dataclass(frozen=True)
class FixResult:
    edits: tuple[Edit, ...] = ()
    unfixable: tuple[UnfixableChange, ...] = ()
    llm_alternatives: tuple[Edit, ...] = ()
    llm_status: str | None = None


@dataclass(frozen=True)
class PRResult:
    opened: bool = False
    pr_url: str | None = None
    body_file: str | None = None
    error: str | None = None
    message: str = ""


RepoFiles = dict[str, str]  # relative POSIX path -> file content snapshot


@dataclass(frozen=True)
class PipelineResult:
    """Everything one run produces; consumed by the CLI and the web UI."""

    spec_v1: str
    spec_v2: str
    repo: str
    api_name: str = "API"
    version_from: str = "v1"
    version_to: str = "v2"
    changes: tuple[BreakingChange, ...] = ()
    impacts: tuple[Impact, ...] = ()
    fixes: FixResult = field(default_factory=FixResult)
    patch: str = ""
    report: str = ""
    pr_body: str = ""


def group_changes(
    changes: list[BreakingChange] | tuple[BreakingChange, ...],
) -> list[tuple[BreakingChange, list[BreakingChange]]]:
    """Collapse identical changes reported on several endpoints; order follows first sight."""
    groups: dict[tuple[str | None, ...], list[BreakingChange]] = {}
    for c in changes:
        groups.setdefault(c.group_key, []).append(c)
    return [(members[0], members) for members in groups.values()]
