"""Human-readable Markdown report and PR body. No timestamps, so output is reproducible."""

from __future__ import annotations

from collections import Counter

from selfmaintaining.models import BreakingChange, FixResult, Impact, Severity, group_changes
from selfmaintaining.patcher.patcher import net_changes

MANUAL = "MANUAL REVIEW REQUIRED"
_ORDER = (Severity.CRITICAL, Severity.MAJOR, Severity.MINOR)


def _files_by_ref(impacts: list[Impact] | tuple[Impact, ...]) -> dict[str, list[Impact]]:
    out: dict[str, list[Impact]] = {}
    for impact in impacts:
        for ref in impact.change_refs:
            out.setdefault(ref, []).append(impact)
    return out


def write_report(
    changes: list[BreakingChange] | tuple[BreakingChange, ...],
    impacts: list[Impact] | tuple[Impact, ...],
    fix_result: FixResult,
    patch: str,
    *,
    api_name: str = "API",
    version_from: str = "v1",
    version_to: str = "v2",
) -> str:
    by_ref = _files_by_ref(impacts)
    out: list[str] = [f"# {api_name}: breaking-change report ({version_from} -> {version_to})", ""]

    out += ["## Summary", ""]
    if not changes:
        out += ["No breaking changes detected between the two spec versions.", ""]
    else:
        groups = group_changes(changes)
        gcounts = Counter(rep.severity for rep, _ in groups)
        out += [
            f"- **{len(groups)}** distinct breaking change(s): "
            + ", ".join(f"{gcounts[s]} {s.value}" for s in _ORDER if gcounts[s]),
            f"- **{len(impacts)}** impacted file(s), "
            f"**{len(net_changes(fix_result.edits))}** patched, "
            f"**{len(fix_result.unfixable)}** item(s) need manual work",
            "",
        ]

    out += ["## Breaking changes", ""]
    if not changes:
        out += ["_None._", ""]
    for c, members in group_changes(changes):
        multi = len({m.path for m in members if m.path}) > 1
        out += [
            f"### [{c.severity.value.upper()}] {c.describe(multi_endpoint=multi)}",
            "",
        ]
        out += [f"- Type: `{c.change_type.value}`"]
        endpoints = sorted({f"{m.method} {m.path}" for m in members if m.path})
        if endpoints:
            out += ["- Endpoint(s): " + ", ".join(f"`{e}`" for e in endpoints)]
        if c.field:
            out += [f"- Field/parameter: `{c.field}`" + (f" ({c.location})" if c.location else "")]
        if c.old_value is not None or c.new_value is not None:
            out += [f"- Old: `{c.old_value or 'absent'}` / New: `{c.new_value or 'absent'}`"]
        if c.replacement and c.change_type.value == "endpoint-removed":
            out += [f"- Possible replacement: `{c.replacement}`"]
        hits = sorted({i.file_path for m in members for i in by_ref.get(m.ref, [])})
        if hits:
            out += ["- Used in: " + ", ".join(f"`{h}`" for h in hits)]
        else:
            out += ["- No usages found in the target repository."]
        out += [""]

    out += ["## Impacted files", ""]
    if not impacts:
        out += ["_No impacted files._", ""]
    for i in impacts:
        out += [
            f"- `{i.file_path}`: {i.match_count} matching line(s), first at line {i.first_line}"
        ]
    out += [""] if impacts else []

    out += ["## Proposed fixes", ""]
    if not fix_result.edits:
        out += ["No changes proposed.", ""]
    for e in fix_result.edits:
        label = f" **{MANUAL}**" if e.manual_review else ""
        out += [f"- `{e.file_path}`: `{e.rule}` ({e.note}){label}"]
    out += [""] if fix_result.edits else []

    if fix_result.unfixable:
        out += ["## Needs manual work", ""]
        for u in fix_result.unfixable:
            where = ""
            if u.file_path:
                where = f"`{u.file_path}`"
                if u.line_range:
                    a, b = u.line_range
                    where += f" line {a}" if a == b else f" lines {a}-{b}"
                where += ": "
            out += [f"- {where}{u.reason} (`{u.change_ref}`)"]
        out += [""]

    if fix_result.llm_alternatives or fix_result.llm_status:
        out += ["## LLM-assisted alternatives (optional mode)", ""]
        if fix_result.llm_status:
            out += [f"- Status: {fix_result.llm_status}"]
        for e in fix_result.llm_alternatives:
            out += [f"- `{e.file_path}`: LLM alternative ({e.note}) **{MANUAL}**"]
        out += [""]

    out += ["## Patch", ""]
    out += ["```diff", patch.rstrip("\n"), "```", ""] if patch else ["No changes proposed.", ""]
    return "\n".join(out)


def write_pr_body(
    report: str, *, api_name: str, version_from: str, version_to: str, impacts_count: int
) -> str:
    head = (
        f"## Update {api_name} integration: {version_from} -> {version_to}\n\n"
        f"Opened by **Self-Maintaining APIs**. {impacts_count} file(s) reference the changed API.\n"
        f"Items marked **{MANUAL}** are best-effort placeholders: "
        "please verify them before merging.\n\n---\n\n"
    )
    return head + report
