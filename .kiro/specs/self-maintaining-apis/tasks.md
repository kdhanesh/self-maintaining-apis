# Implementation Plan: Self-Maintaining APIs

## Overview

Build the tool as a staged, deterministic pipeline (`load specs → diff → scan → fix → patch → report → PR`) under `src/selfmaintaining/` with shared frozen dataclasses in `models.py`, typed exceptions in `errors.py`, and an orchestrator shared by the CLI and the FastAPI web UI. Each task wires its stage into the orchestrator so no code is left orphaned. Default mode requires no credentials and makes no network calls except user-supplied URL spec fetching; LLM mode and GitHub PR creation are optional, lazy, and always fall back to the deterministic/local-file path. Tests mirror the package structure, run with a clean environment, and include Hypothesis property tests for the pure stages.

## Tasks

- [x] 1. Project scaffolding, models, and errors
  - [x] 1.1 Create package layout, `pyproject.toml` (src layout, editable install), `requirements.txt` / `requirements-dev.txt`
    - Create `src/selfmaintaining/` with empty `differ/`, `scanner/`, `fixer/`, `report/`, `patcher/`, `pr/`, `web/` subpackages, `cli.py`, `__main__.py`
    - Configure `pip install -e .` exposing the CLI; pytest, hypothesis, ruff, mypy in dev requirements
    - _Requirements: 4.5 (no-key default), project conventions_
  - [x] 1.2 Implement `models.py` (Severity, ChangeType, Spec, BreakingChange, Match, Impact, Edit, UnfixableChange, FixResult, PRResult, RepoFiles) and `errors.py` (SpecLocationError, SpecFormatError, SpecVersionError, SpecFetchError, RepoScanError, FixValidationError, PRError)
    - Frozen dataclasses with modern typing; typed exceptions carrying the offending input and reason
    - _Requirements: 2.7 (change record fields), 1.2–1.5 (error classes), 3.6, 7.3_

- [x] 2. Spec loader (`differ/loader.py`)
  - [x] 2.1 Implement `load_spec(location)` and `load_specs(v1, v2)`
    - File or URL resolution (httpx with 10 s timeout, the only default-mode network call), JSON then YAML parse, top-level `openapi >= 3.0.0` validation, ≤50 MB size bound, missing/empty location identification without loading the other
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_
  - [x]* 2.2 Write unit tests for the loader
    - Valid JSON/YAML files, URL fetch via mocked httpx (success and each failure class), each error class, version gate
    - _Requirements: 1.1–1.5_

- [x] 3. Spec differ (`differ/diff.py`)
  - [x] 3.1 Implement `diff_specs(v1, v2)` with the six breaking-change rules
    - Endpoint removed (critical), field removed (major), field renamed (major, type-preserving matching in sorted order), type changed (major, with widening exemption), parameter became required (major), auth scheme changed (critical); each change carries type, severity, endpoint, method, field, old/new values; v2 additions and non-breaking differences produce nothing; deterministic sorted output
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9_
  - [x]* 3.2 Write unit tests for the differ
    - One example per change type and severity, widening exemption, param became-optional no-change, v2 additions, auth changes
    - _Requirements: 2.1–2.9_
  - [x]* 3.3 Write property tests for the differ
    - **Property 1: Diff soundness** — every reported Breaking_Change corresponds to a real v1→v2 difference matching one of the six rules; **Property 2: v2-addition non-breaking** — synthetic v2 additions never produce a Breaking_Change
    - **Validates: Requirements 2.1–2.9**

- [x] 4. Impact scanner (`scanner/scanner.py`)
  - [x] 4.1 Implement `scan_repo(repo_path, changes)`
    - Walk repo, filter `.py/.js/.jsx/.ts/.tsx`, line-based regex matching on endpoint paths (literal, prefix, last segment) and field names (word-boundary), record Impact entries with first line, match count, per-match (line, text); sorted (path, line); RepoScanError on inaccessible path
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - [x]* 4.2 Write unit tests for the scanner
    - Extension filtering, line-number accuracy, zero-match success, inaccessible repo
    - _Requirements: 3.2–3.6_
  - [x]* 4.3 Write performance smoke test
    - 1,000 synthetic source files in `tmp_path`, scan under 30 s
    - _Requirements: 3.4_

- [x] 5. Deterministic fixer (`fixer/edits.py`, `fixer/deterministic.py`)
  - [x] 5.1 Implement per-language rewrite primitives in `edits.py`
    - Python: `ast`-based reference finding plus conservative word-boundary rewrite excluding string literals and comments; JS/TS: quote- and comment-aware line-based rewrite; post-edit validation (`ast.parse` / brace-quote balance) with revert-and-record on failure
    - _Requirements: 4.1, 4.2_
  - [x] 5.2 Implement `generate_fixes` deterministic rules in `deterministic.py`
    - Rename/replace rewrites; type-adaptation mapping (scalar→array wrap, array→scalar unwrap, numeric→string cast, string→numeric parse; other pairs unfixable); newly required parameter placeholders (`""`/`0`/`false`/`null` by type) flagged `manual_review`; unfixable entries recorded with change id, file, line range, reason; no credentials anywhere in the path
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_
  - [x]* 5.3 Write unit tests for the fixer
    - Each rewrite rule per language, placeholder typing, unfixable type pairs, comment/string-literal exclusion, edit-revert on parse failure
    - _Requirements: 4.1–4.6_
  - [x]* 5.4 Write property tests for the fixer
    - **Property 3: Fix safety** — after a rename edit, no syntactic reference to the old name remains and the file still parses; **Property 4: Fix determinism** — identical inputs produce byte-identical edits
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.6_

- [x] 6. Patch and report writers (`patcher/patcher.py`, `report/writer.py`)
  - [x] 6.1 Implement `build_patch` with `difflib.unified_diff`
    - One hunk set per modified file, files sorted by path, `a/`/`b/` prefixes, no timestamps, empty patch (zero hunks) when no fixes
    - _Requirements: 6.1, 6.2_
  - [x] 6.2 Implement `write_report` Markdown output
    - Summary by severity, per-change entries (with no-impacted-code statements), impacted files, proposed fixes with `MANUAL REVIEW REQUIRED` labels, no-changes-proposed statement on empty patch
    - _Requirements: 6.2, 6.3, 6.4, 6.5_
  - [x]* 6.3 Write unit tests for patcher and report writer
    - Hunk-per-file, empty patch, all report sections, labels
    - _Requirements: 6.1–6.5_

- [x] 7. PR opener (`pr/opener.py`)
  - [x] 7.1 Implement `open_pr`
    - Token set: derive remote via `git remote get-url origin`, branch, `git apply`, commit, push, `POST /repos/{owner}/{repo}/pulls` via httpx within a 120 s budget, PR body with dependency name, versions, impact summary; failure (auth / repo-access / unspecified) falls back to local PR body file without modifying the repo. Token unset: write `pr-body-<dependency>.md` and return the absolute path (success path). No report and no token: no action, "no pull request content to publish"
    - _Requirements: 7.1, 7.2, 7.3, 7.4_
  - [x]* 7.2 Write unit tests for the PR opener
    - No token → body file + absolute path; token set → mocked httpx (success, each failure category); no report + no token → no action
    - _Requirements: 7.1–7.4_

- [x] 8. Demo fixtures (`demo/`)
  - [x] 8.1 Create PaymentsAPI v1/v2 OpenAPI specs and sample app
    - Two valid OpenAPI 3.x specs whose differences exercise every Breaking_Change type at least once; sample Python + JS app calling every v1 endpoint and referencing every removed/changed field, nothing outside the v1 spec; self-contained, no code shared with `src/`
    - _Requirements: 9.1, 9.2, 9.5_
  - [x]* 8.2 Write end-to-end test on the fixtures
    - Full flow on a `tmp_path` copy of the sample app: expected change set, impacted files, patch contains expected rewrites, report text, wall clock under 60 s; no credentials set
    - _Requirements: 9.3, 9.4, 9.5_

- [x] 9. CLI and orchestrator (`cli.py`, `__main__.py`)
  - [x] 9.1 Implement the pipeline orchestrator and CLI wiring
    - Shared `run_pipeline(spec_v1, spec_v2, repo, llm, out_dir)` used later by the web UI; argparse flags `--spec-v1 --spec-v2 --repo [--llm] [--out-dir]`; writes `patch.diff`, `report.md`, PR body file to out dir; exit 0 even with zero fixes, non-zero with message on load/validation errors; user-facing printing only in the CLI, `logging` elsewhere
    - _Requirements: 1.2–1.5, 6.1–6.3, 7.2, 7.4, 4.5_
  - [x]* 9.2 Write CLI integration tests (deterministic mode, clean environment)
    - Deterministic full run on demo fixtures via subprocess / entry point; repeated-run byte-identical patch and report
    - _Requirements: 4.5, 9.3, 9.4_

- [x] 10. Optional LLM mode (`fixer/llm.py`)
  - [x] 10.1 Implement lazy LLM refinement with strict fallback
    - `import anthropic` inside the function body, only when `ANTHROPIC_API_KEY` is set and `--llm` enabled; suggestions validated by the same parse checks as deterministic edits; empty/unparsable/failed validation discarded with recorded reason; at most 2 retries, 60 s timeout, then deterministic completion; deterministic fix always present alongside labeled LLM alternatives
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_
  - [x]* 10.2 Write LLM-mode tests with a stub client
    - Stub/fake client injected; assert fallback on API failure, on invalid suggestion, on timeout; assert key-unset runs never import `anthropic` or make network calls
    - _Requirements: 5.3, 5.4, 5.5, 5.6_

- [x] 11. Web UI (`web/app.py`, `web/static/`)
  - [x] 11.1 Implement the FastAPI app and API endpoints
    - `GET /` serving the single page, `POST /api/analyze` (returns run id; `GET /api/runs/{id}` polls pending/running/done/error), `POST /api/open-pr` returning PR URL or local file path / error; orchestrator shared with the CLI; no external API calls in default mode
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_
  - [x] 11.2 Implement the single-page frontend (`index.html`, `app.js`, `style.css`)
    - Plain ES2020+, no framework/build step/CDN; `fetch`-based DOM updates; breaking changes with severity, impacted files list, diff view of the patch; "Open PR" button disables while running, re-enables on failure with the error shown and results kept; progress indication while analysis runs; empty state with disabled button on zero breaking changes
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_
  - [x]* 11.3 Write web UI tests (FastAPI TestClient)
    - Analyze happy path, empty state, run polling, open-pr success and failure, all with mocked pipeline edges and clean environment
    - _Requirements: 8.1–8.6_

- [x] 12. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Lint, typing, and final verification
  - [x] 13.1 Run `ruff` (lint + format) and `mypy` on core modules; fix reported issues
    - Whole suite green with clean environment (no `ANTHROPIC_API_KEY`, no `GITHUB_TOKEN`), single-shot pytest run
    - _Requirements: 4.5, 5.3, 9.3, 9.4_

- [ ] 14. Server base URL change detection and deterministic rewrite (self-contained, standalone-implementable)
  - [ ] 14.1 Implement base URL extraction and differ detection
    - In `differ/`: `extract_base_url(spec)` returning the first entry of the top-level `servers` field, defaulting to `/` when absent (or when the field is empty/malformed); detect a changed base URL between v1 and v2 as a `critical` Breaking_Change of type `server-base-url-changed` carrying old/new URL values; no change reported when identical (including both defaulting to `/`)
    - _Requirements: 10.1, 10.6_
  - [ ] 14.2 Extend scanning for old base URL and version path segment
    - In `scanner/`: for a `server-base-url-changed` change, search `.py/.js/.jsx/.ts/.tsx` files for references to the old Server_Base_URL and to its version path segment (e.g. `/v1`), recording each matching file as an Impacted_File with first line, match count, and per-match line/text (same record shape as endpoint/field matches)
    - _Requirements: 10.2_
  - [ ] 14.3 Implement deterministic rewrite rule for base URLs
    - In `fixer/`: replace every occurrence of the old Server_Base_URL with the new one in each Impacted_File, including occurrences inside string literals; where a version path segment cannot be uniquely attributed to the old base URL (ambiguous match), leave it unchanged and record a report entry with file path, line, matched text, and reason; no credentials required anywhere in the path
    - _Requirements: 10.3, 10.4_
  - [ ] 14.4 Wire rewrites into patch/report and write unit tests
    - Ensure every base-URL rewrite appears as a hunk in the Patch for the affected file, and the Report lists each rewritten and unrewritten occurrence for the `server-base-url-changed` change; no base-URL edits when URLs are identical
    - Unit tests: extraction with present/absent/empty `servers` field, detection of changed vs identical URLs, scan matching of URL and version segment, rewrite including string literals, ambiguity skip with recorded reason, no-edit case
    - _Requirements: 10.4, 10.5, 10.6_

- [ ] 15. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (diff soundness, v2-addition non-breaking, fix safety, determinism); unit tests cover examples and edge cases
- The default mode must complete the entire flow with zero credentials; URL spec fetching is the only permitted default-mode network call
- No task here deploys anything or requires user acceptance testing; the PR is only opened against the user-specified target repo at runtime

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "3.1", "8.1"] },
    { "id": 2, "tasks": ["2.2", "3.2", "3.3", "4.1", "5.1"] },
    { "id": 3, "tasks": ["4.2", "4.3", "5.2", "6.1", "6.2"] },
    { "id": 4, "tasks": ["5.3", "5.4", "6.3", "7.1", "8.2"] },
    { "id": 5, "tasks": ["7.2", "9.1"] },
    { "id": 6, "tasks": ["9.2", "10.1", "11.1"] },
    { "id": 7, "tasks": ["10.2", "11.2"] },
    { "id": 8, "tasks": ["11.3", "13.1"] },
    { "id": 9, "tasks": ["14.1"] },
    { "id": 10, "tasks": ["14.2", "14.3"] },
    { "id": 11, "tasks": ["14.4"] }
  ]
}
```
