"""Orchestrator shared by the CLI and the web UI: load -> diff -> scan -> fix -> patch -> report."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.differ.loader import load_specs
from selfmaintaining.fixer.deterministic import generate_fixes
from selfmaintaining.models import FixResult, PipelineResult
from selfmaintaining.patcher.patcher import build_patch
from selfmaintaining.report.writer import write_pr_body, write_report
from selfmaintaining.scanner.scanner import load_repo_files, scan_repo

log = logging.getLogger(__name__)


def _info(doc: dict, key: str, default: str) -> str:
    value = (doc.get("info") or {}).get(key)
    return str(value) if value else default


def run_pipeline(
    spec_v1: str,
    spec_v2: str,
    repo: str | Path,
    llm: bool = False,
    out_dir: str | Path | None = None,
) -> PipelineResult:
    """Run the whole flow. Never writes into the target repo; artifacts go to `out_dir`."""
    s1, s2 = load_specs(spec_v1, spec_v2)
    changes = diff_specs(s1, s2)
    impacts = scan_repo(repo, changes)
    files = load_repo_files(repo, [i.file_path for i in impacts])
    fixes: FixResult = generate_fixes(changes, impacts, files)

    if llm:
        from selfmaintaining.fixer import (
            llm as llm_mod,  # safe: the SDK itself is imported lazily inside
        )

        if os.environ.get("ANTHROPIC_API_KEY"):
            fixes = llm_mod.refine_with_llm(changes, impacts, files, fixes)
        else:
            recorded = llm_mod.recorded_alternatives(repo, files)
            status = (
                "LLM mode: no ANTHROPIC_API_KEY set. Showing recorded suggestions written ahead of "
                "time (no live API call was made)"
                if recorded
                else "LLM mode skipped: ANTHROPIC_API_KEY is not set"
            )
            fixes = FixResult(fixes.edits, fixes.unfixable, recorded, status)

    api_name = _info(s2.document, "title", _info(s1.document, "title", "API"))
    v_from, v_to = _info(s1.document, "version", "v1"), _info(s2.document, "version", "v2")
    patch = build_patch(fixes)
    report = write_report(
        changes, impacts, fixes, patch, api_name=api_name, version_from=v_from, version_to=v_to
    )
    pr_body = write_pr_body(
        report, api_name=api_name, version_from=v_from, version_to=v_to, impacts_count=len(impacts)
    )

    result = PipelineResult(
        spec_v1=spec_v1,
        spec_v2=spec_v2,
        repo=str(repo),
        api_name=api_name,
        version_from=v_from,
        version_to=v_to,
        changes=tuple(changes),
        impacts=tuple(impacts),
        fixes=fixes,
        patch=patch,
        report=report,
        pr_body=pr_body,
    )
    if out_dir is not None:
        write_artifacts(result, out_dir)
    return result


def write_artifacts(result: PipelineResult, out_dir: str | Path) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"patch": out / "patch.diff", "report": out / "report.md"}
    paths["patch"].write_text(result.patch, encoding="utf-8")
    paths["report"].write_text(result.report, encoding="utf-8")
    return {k: str(v.resolve()) for k, v in paths.items()}
