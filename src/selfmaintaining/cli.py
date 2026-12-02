"""Command line interface: `python -m selfmaintaining --spec-v1 ... --spec-v2 ... --repo ...`."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import Counter
from pathlib import Path

from selfmaintaining.errors import SelfMaintainingError
from selfmaintaining.models import PipelineResult, group_changes
from selfmaintaining.pipeline import run_pipeline, write_artifacts
from selfmaintaining.pr.opener import open_pr


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="selfmaintaining", description="Dependabot for APIs.")
    p.add_argument("--spec-v1", required=True, help="old OpenAPI spec (file path or URL)")
    p.add_argument("--spec-v2", required=True, help="new OpenAPI spec (file path or URL)")
    p.add_argument("--repo", required=True, help="local path of the repository to fix")
    p.add_argument(
        "--llm", action="store_true", help="optional LLM refinement (needs ANTHROPIC_API_KEY)"
    )
    p.add_argument(
        "--out-dir", default="out", help="where patch.diff, report.md and the PR body go"
    )
    p.add_argument(
        "--open-pr",
        action="store_true",
        help="open a real PR if GITHUB_TOKEN is set (otherwise only write the PR body file)",
    )
    return p


def summarize(result: PipelineResult) -> str:
    groups = group_changes(result.changes)  # same counting as the report and web UI
    counts = Counter(rep.severity.value for rep, _ in groups)
    sev = ", ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "none"
    return (
        f"{result.api_name}: {result.version_from} -> {result.version_to}\n"
        f"  breaking changes : {len(groups)} ({sev})\n"
        f"  impacted files   : {len(result.impacts)}\n"
        f"  edits proposed   : {len(result.fixes.edits)}\n"
        f"  needs manual work: {len(result.fixes.unfixable)}"
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    try:
        result = run_pipeline(args.spec_v1, args.spec_v2, args.repo, llm=args.llm)
    except SelfMaintainingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    paths = write_artifacts(result, args.out_dir)
    token = os.environ.get("GITHUB_TOKEN") if args.open_pr else None
    pr = open_pr(
        result.patch, result.pr_body, Path(args.repo), token, args.out_dir, api_name=result.api_name
    )
    print(summarize(result))
    print(f"  patch  : {paths['patch']}\n  report : {paths['report']}")
    print(f"  pr     : {pr.pr_url or pr.body_file or pr.message}")
    if pr.error:
        print(f"  note   : {pr.error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
