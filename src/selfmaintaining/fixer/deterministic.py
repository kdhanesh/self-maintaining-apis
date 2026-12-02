"""Deterministic, key-free fix generation (rename, type, parameter, auth and base URL rules).

Same input always yields byte-identical edits. Anything the rules cannot fix safely is
recorded as an `UnfixableChange` with file, line range and reason, never silently dropped.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from selfmaintaining.errors import FixValidationError
from selfmaintaining.fixer import edits as ed
from selfmaintaining.fixer.base_url import rewrite_base_url
from selfmaintaining.models import (
    BreakingChange,
    ChangeType,
    Edit,
    FixResult,
    Impact,
    RepoFiles,
    UnfixableChange,
)
from selfmaintaining.scanner.patterns import auth_header, comment_start, patterns_for


def _lines_matching(text: str, suffix: str, change: BreakingChange) -> list[int]:
    pats = patterns_for(change)
    out: list[int] = []
    for n, line in enumerate(text.splitlines(), start=1):
        code = line[: comment_start(line, suffix)]
        if any(p.search(code) for p in pats):
            out.append(n)
    return out


def _range(lines: list[int]) -> tuple[int, int] | None:
    return (min(lines), max(lines)) if lines else None


def _single(value: str | None) -> str | None:
    return value if value and "|" not in value and value != "any" else None


def generate_fixes(
    changes: list[BreakingChange] | tuple[BreakingChange, ...],
    impacts: list[Impact] | tuple[Impact, ...],
    repo_files: RepoFiles,
) -> FixResult:
    files_for: dict[str, list[str]] = {}
    for impact in impacts:
        for ref in impact.change_refs:
            files_for.setdefault(ref, []).append(impact.file_path)

    current = dict(repo_files)
    edits: list[Edit] = []
    unfixable: list[UnfixableChange] = []
    seen: set[tuple[str | None, ...]] = set()
    bearer_replaces_key = any(
        c.change_type is ChangeType.AUTH_CHANGED and (c.new_value or "") == "http(bearer)"
        for c in changes
    )

    def give_up(change: BreakingChange, file: str | None, lines: list[int], reason: str) -> None:
        unfixable.append(UnfixableChange(change.ref, file, _range(lines), reason))

    def apply(
        change: BreakingChange,
        file: str,
        rule: str,
        new_text: str,
        *,
        manual: bool = False,
        note: str = "",
    ) -> None:
        old_text = current[file]
        if new_text == old_text:
            return
        try:
            ed.validate(file, new_text)
        except FixValidationError as exc:
            give_up(
                change,
                file,
                _lines_matching(old_text, PurePosixPath(file).suffix, change),
                f"edit reverted: {exc.reason}",
            )
            return
        edits.append(Edit(file, old_text, new_text, rule, change.ref, manual, note))
        current[file] = new_text

    for change in sorted(changes, key=lambda c: c.sort_key):
        key = change.group_key
        if key in seen:
            continue
        seen.add(key)
        files = sorted(f for f in files_for.get(change.ref, []) if f in current)
        if not files:
            continue
        for file in files:
            suffix = PurePosixPath(file).suffix
            text = current[file]
            before = len(edits)
            lines = _lines_matching(text, suffix, change)

            match change.change_type:
                case ChangeType.ENDPOINT_REMOVED:
                    hint = (
                        f" Possible replacement in v2: {change.replacement}."
                        if change.replacement
                        else ""
                    )
                    give_up(
                        change,
                        file,
                        lines,
                        "Endpoint was removed and has no automatic equivalent." + hint,
                    )
                    continue

                case ChangeType.FIELD_REMOVED:
                    give_up(
                        change,
                        file,
                        lines,
                        f"Field '{change.field}' no longer exists and no replacement is known.",
                    )
                    continue

                case ChangeType.FIELD_RENAMED:
                    old, new = change.old_name or "", change.new_name or ""
                    rewrite = ed.rename_reads if change.location == "response" else ed.rename_writes
                    apply(
                        change,
                        file,
                        "rename",
                        rewrite(text, suffix, old, new),
                        note=f"{old} -> {new}",
                    )

                case ChangeType.TYPE_CHANGED:
                    old_t, new_t = _single(change.old_value), _single(change.new_value)
                    if not (
                        old_t
                        and new_t
                        and ed.type_pair_supported(old_t, new_t)
                        and ed.type_pair_supported(new_t, old_t)
                    ):
                        give_up(
                            change,
                            file,
                            lines,
                            f"No automatic adaptation for type change "
                            f"{change.old_value} -> {change.new_value}.",
                        )
                        continue
                    if (
                        change.location == "response"
                    ):  # value now arrives as new_t, code expects old_t
                        out = ed.adapt_reads(text, suffix, change.field or "", new_t, old_t)
                    else:  # code sends old_t, API now wants new_t
                        out = ed.adapt_writes(text, suffix, change.field or "", old_t, new_t)
                    apply(change, file, "type-adapt", out, note=f"{old_t} <-> {new_t}")

                case ChangeType.PARAM_BECAME_REQUIRED:
                    type_name = (change.new_value or "").rsplit("(", 1)[-1].rstrip(")")
                    out, fixed, missing = ed.insert_param(
                        text,
                        suffix,
                        change.path,
                        change.method,
                        change.field or "",
                        _single(type_name) or "string",
                    )
                    apply(
                        change,
                        file,
                        "param-insert",
                        out,
                        manual=True,
                        note=f"placeholder for '{change.field}'",
                    )
                    if missing:
                        give_up(
                            change,
                            file,
                            lines,
                            "Call site has no params dict to extend; "
                            "add the required parameter by hand.",
                        )

                case ChangeType.SERVER_BASE_URL_CHANGED:
                    old_url, new_url = change.old_value or "/", change.new_value or "/"
                    out, rewritten, skipped = rewrite_base_url(text, old_url, new_url)
                    where = ", ".join(str(n) for n in rewritten)
                    apply(
                        change,
                        file,
                        "base-url",
                        out,
                        note=f"{old_url} -> {new_url} on line(s) {where}",
                    )
                    for item in skipped:
                        give_up(
                            change,
                            file,
                            [item.line],
                            f"'{item.matched}' left unchanged: {item.reason}.",
                        )
                    if skipped:
                        continue

                case ChangeType.AUTH_CHANGED:
                    header = auth_header(change)
                    if header and bearer_replaces_key:
                        apply(
                            change,
                            file,
                            "auth-swap",
                            ed.swap_api_key_header(text, suffix, header),
                            manual=True,
                            note=f"{header} -> Authorization: Bearer",
                        )
                    else:
                        give_up(
                            change,
                            file,
                            lines,
                            "Authentication scheme changed; update credentials handling by hand.",
                        )

            if len(edits) == before and not any(
                u.change_ref == change.ref and u.file_path == file for u in unfixable
            ):
                give_up(
                    change,
                    file,
                    lines,
                    "Usage pattern not recognised by the deterministic rules; review manually.",
                )

    unfixable.sort(key=lambda u: (u.file_path or "", u.line_range or (0, 0), u.change_ref))
    return FixResult(edits=tuple(edits), unfixable=tuple(unfixable))
