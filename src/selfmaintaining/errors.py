"""Typed exceptions. Each carries the offending input and the reason."""

from __future__ import annotations


class SelfMaintainingError(Exception):
    """Base class for all expected, user-facing errors."""


class SpecLocationError(SelfMaintainingError):
    def __init__(self, location: str | None, reason: str, which: str | None = None) -> None:
        self.location = location
        self.reason = reason
        self.which = which
        label = f"{which}: " if which else ""
        super().__init__(f"{label}invalid spec location {location!r}: {reason}")


class SpecFormatError(SelfMaintainingError):
    def __init__(self, location: str, reason: str) -> None:
        self.location = location
        self.reason = reason
        super().__init__(f"{location}: not a valid JSON/YAML OpenAPI document: {reason}")


class SpecVersionError(SelfMaintainingError):
    def __init__(self, location: str, found: str | None) -> None:
        self.location = location
        self.found = found
        what = (
            "missing 'openapi' version field" if found is None else f"unsupported version {found!r}"
        )
        super().__init__(f"{location}: {what} (OpenAPI 3.0.0 or higher required)")


class SpecFetchError(SelfMaintainingError):
    def __init__(self, url: str, reason: str) -> None:
        self.url = url
        self.reason = reason
        super().__init__(f"could not fetch {url}: {reason}")


class RepoScanError(SelfMaintainingError):
    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"cannot scan repository {path!r}: {reason}")


class FixValidationError(SelfMaintainingError):
    """Internal: an edit produced code that no longer parses. Never surfaces."""

    def __init__(self, file_path: str, reason: str) -> None:
        self.file_path = file_path
        self.reason = reason
        super().__init__(f"{file_path}: edit failed validation: {reason}")


class PRError(SelfMaintainingError):
    CATEGORIES = ("authentication", "repo-access", "unspecified")

    def __init__(self, category: str, reason: str) -> None:
        self.category = category if category in self.CATEGORIES else "unspecified"
        self.reason = reason
        super().__init__(f"pull request failed ({self.category}): {reason}")
