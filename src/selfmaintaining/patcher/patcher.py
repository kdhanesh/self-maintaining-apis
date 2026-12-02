"""Unified-diff patch generation. Deterministic: sorted files, no timestamps."""

from __future__ import annotations

import difflib

from selfmaintaining.models import Edit, FixResult


def net_changes(edits: tuple[Edit, ...] | list[Edit]) -> dict[str, tuple[str, str]]:
    """Per file: (original text, final text) after chaining every edit in order."""
    out: dict[str, tuple[str, str]] = {}
    for e in edits:
        original = out[e.file_path][0] if e.file_path in out else e.old_text
        out[e.file_path] = (original, e.new_text)
    return {path: pair for path, pair in sorted(out.items()) if pair[0] != pair[1]}


def _lines(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n\\ No newline at end of file\n"
    return lines


def build_patch(fix_result: FixResult) -> str:
    """Unified diff (git-apply compatible) for all edited files; '' when nothing changed."""
    chunks: list[str] = []
    for path, (before, after) in net_changes(fix_result.edits).items():
        body = "".join(
            difflib.unified_diff(_lines(before), _lines(after), f"a/{path}", f"b/{path}", n=3)
        )
        if body:
            chunks.append(f"diff --git a/{path} b/{path}\n{body}")
    return "".join(chunks)
