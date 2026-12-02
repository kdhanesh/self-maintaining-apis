# Design Document — Self-Maintaining APIs

## Overview

Self-Maintaining APIs is a CLI-first, web-UI-served tool that compares two versions of an OpenAPI 3.x specification, finds the breaking changes, locates the consumer code affected by them in a local repository, proposes deterministic code fixes, and packages the result as a unified-diff patch, a report, and optionally a GitHub pull request.

The pipeline is a pure, deterministic data flow:

```
load specs → diff → scan → fix → patch → report → PR
```

Every stage is a pure function over data (specs, repo files, change records) except the explicitly bounded I/O edges: reading specs (local file or user-supplied URL), reading repo files, and the two optional network features (Anthropic LLM mode, GitHub PR creation) that are off by default and never required. The default mode satisfies the no-API-key hard rule: the whole flow runs with zero credentials and no third-party network calls; URL spec fetching is the only network call permitted, and only when the user passes a URL instead of a file path.

Key design decisions:

1. **Determinism first.** All generated artifacts (patch, report, PR body) are byte-identical across runs on identical input. No timestamps, no randomness, sorted iteration everywhere. LLM mode is additive and never part of the deterministic output.
2. **Small pure stages.** Each pipeline stage consumes and produces plain dataclasses, so each is unit-testable and property-testable in isolation.
3. **Lazy optional integrations.** `anthropic` is imported only inside the LLM code path, only when `ANTHROPIC_API_KEY` is set and the user enabled LLM mode. `httpx` is used for GitHub REST calls and URL fetching; neither touches the network in default mode (except URL spec fetch).
4. **No build-step web UI.** One HTML page with plain JavaScript served by FastAPI; the API endpoints return JSON consumed by `fetch`.

## Architecture

### Module layout

```
selfmaintaining/
  __init__.py
  __main__.py          # CLI entry: python -m selfmaintaining ...
  cli.py               # argparse wiring, user-facing output
  models.py            # shared dataclasses (BreakingChange, Impact, Fix, ...)
  differ/
    __init__.py
    loader.py          # spec loading: file/URL, JSON/YAML, validation
    diff.py            # breaking-change detection
  scanner/
    __init__.py
    scanner.py         # repo scan for endpoint/field references
  fixer/
    __init__.py
    deterministic.py   # rename/replace/type-adaptation rules
    llm.py             # lazy anthropic import, validation, fallback
    edits.py           # syntax-aware edit application (AST + regex)
  report/
    __init__.py
    writer.py          # Markdown report
  patcher/
    __init__.py
    patcher.py         # unified-diff patch generation (difflib)
  pr/
    __init__.py
    opener.py          # GitHub PR via httpx, or PR-body file fallback
  web/
    __init__.py
    app.py             # FastAPI app
    static/index.html  # single-page UI
    static/app.js
    static/style.css
demo/
  paymentsapi_v1.yaml (or .json)
  paymentsapi_v2.yaml
  sample_app/          # Python + JS app using v1
tests/
  test_loader.py  test_diff.py  test_scanner.py  test_fixer.py
  test_patcher.py  test_report.py  test_pr.py  test_web.py
  test_e2e_demo.py  test_properties.py
```

(The steering rules list modules `differ/ scanner/ fixer/ report/ pr/ web/`; `patcher/` is added as its own stage because patch generation is a distinct, independently testable concern. If the top-level package should live under `src/`, the same tree applies under `src/selfmaintaining/`.)

### Data flow

```mermaid
flowchart LR
  A[spec v1 + v2<br/>file or URL] --> L[loader.load_specs]
  L --> D[differ.diff_specs]
  D --> S[scanner.scan_repo]
  S --> F[fixer.generate_fixes]
  D --> F
  F --> P[patcher.build_patch]
  F --> R[report.write_report]
  R --> PR[pr.open_pr]
  F --> W[web UI state]
  W --> PR
```

The orchestrator (in `cli.py`, also used by `web/app.py`) runs the stages in order and threads the results:

1. `load_specs(v1_loc, v2_loc) -> tuple[Spec, Spec]` — parse + validate.
2. `diff_specs(v1, v2) -> list[BreakingChange]` — pure.
3. `scan_repo(repo_path, changes) -> list[Impact]` — reads files, pure per-file matching.
4. `generate_fixes(changes, impacts, repo_files) -> FixResult` — deterministic edits, optional LLM refinement.
5. `build_patch(fix_result, repo_files) -> str` (unified diff).
6. `write_report(...) -> str` (Markdown).
7. `open_pr(patch, report, ...) -> PRResult` — network only if `GITHUB_TOKEN` set, else local file.

### Configuration

All configuration comes from the environment / CLI flags; nothing is stored:

- Spec locations: positional CLI args (`--spec-v1`, `--spec-v2`) or web form fields.
- `--repo` target repository path.
- `--llm` flag (opt-in LLM mode; effective only if `ANTHROPIC_API_KEY` is set).
- `GITHUB_TOKEN` — enables real PR creation.
- `--out-dir` for artifacts (patch, report, PR body file). Defaults to `./out`.

## Components and Interfaces

All public functions are typed; errors are raised as typed exceptions (see Error Handling). Signatures below are the contract the stages implement.

### Spec_Differ (`differ/`)

```python
def load_spec(location: str) -> Spec:
    """Load one OpenAPI spec from a file path or URL (JSON or YAML).
    Raises SpecLocationError, SpecFormatError, SpecVersionError."""

def diff_specs(v1: Spec, v2: Spec) -> list[BreakingChange]:
    """Pure: compute breaking changes with severities, deterministically
    ordered (sorted by endpoint, method, field)."""
```

`loader.py` resolves the location: if it starts with `http://` or `https://` it fetches via `httpx` with a 10-second timeout (the only default-mode network call); otherwise it reads the file. The document is parsed with `json` or `pyyaml` (YAML parser accepts JSON too, so: try `json.loads`, fall back to `yaml.safe_load`), then validated: top-level `openapi` field present and `>= 3.0.0`, else `SpecVersionError`.

`diff.py` walks paths → methods → requestBody/responses schemas → fields/params and applies the six breaking-change rules from Requirement 2 (endpoint removed, field removed, field renamed, type changed with widening exemption, param became required, auth scheme changed). Type comparison uses the JSON Schema `type` keyword; widening check: `v2.type` is a superset (e.g. v1 `string` → v2 `string | integer` via `anyOf`/`oneOf`, or `integer` → `number`) ⇒ no breaking change. Non-matching differences and pure v2 additions produce nothing (criteria 2.8, 2.9).

Rename detection (criterion 2.3): for the same endpoint and response/request location, a v1 field absent in v2 whose type equals a v2-only field's type is recorded as `field-renamed` with old and new names (this also seeds the Fix_Generator's rename rule). When ambiguous, prefer the first match in sorted field order for determinism.

### Impact_Scanner (`scanner/`)

```python
def scan_repo(repo_path: Path, changes: list[BreakingChange]) -> list[Impact]:
    """Scan .py/.js/.jsx/.ts/.tsx files for references to affected
    endpoint paths and field names. Pure per file."""
```

Walks the repo with `os.walk`, skips non-source extensions and binary-looking files. For each Breaking_Change, builds match patterns from the endpoint path (both `/payments/{id}` literal and `/payments/` prefix and the last path segment) and the field name (word-boundary match, `re.search` with `\b`). Each file is read once and scanned line by line; an `Impact` records file path, first matching line, match count, and per-match (line, matched text). Results are sorted by (path, line) for determinism. A 1,000-file repo completes in well under 30 s since the scan is single-pass regex per file; large repos scale linearly.

### Fix_Generator (`fixer/`)

```python
def generate_fixes(
    changes: list[BreakingChange],
    impacts: list[Impact],
    repo_files: RepoFiles,
    llm_mode: LLMMode = LLMMode.OFF,
) -> FixResult:
    """Produce deterministic edits; optionally refine via LLM."""
```

Deterministic rules (Requirement 4):

- **Rename/replace**: for `field-renamed` / `field-removed`-with-replacement, rewrite syntactic references to the old name in impacted files. For `.py` files, references are found via the `ast` module plus a conservative word-boundary rewrite outside string literals and comments; for JS/TS (no stdlib parser), a line-based rewrite that skips content inside quotes and after `//`/inside `/* */` comments.
- **Type adaptation** (criterion 4.3): scalar→array wraps the expression in `[x]`; array→scalar `x[0]`; numeric→string `str(x)` (Python) / `String(x)` (JS); string→numeric `int(x)`/`float(x)` per target type (Python) or `Number(x)`/`parseInt(x)` (JS). Other type pairs: unfixable → recorded in the report with file/line and reason.
- **Newly required parameter** (criterion 4.4): inserts `name=""` / `name=0` / `name=false` / `name=null` at affected call sites; every such placeholder is labeled `MANUAL REVIEW REQUIRED` in the report.

An edit is applied only if the edited file still parses (`ast.parse` for Python; a lightweight brace/quote balance check for JS). If an edit breaks parsing, it is reverted and recorded as unfixable.

LLM mode (`llm.py`): imports `anthropic` inside the function body, only when the key is set and `--llm` was passed. Each LLM suggestion is validated by the same parse/syntax checks as deterministic edits; failures, empty/unparsable output, or API errors (max 2 retries, 60 s timeout) fall back to the deterministic fix. The report presents deterministic and LLM alternatives as distinct labeled entries; the deterministic fix is always present.

`edits.py` holds the per-language rewrite primitives so both modes share validation.

### Patcher (`patcher/`)

```python
def build_patch(fix_result: FixResult, repo_files: RepoFiles) -> str:
    """Unified diff of all edited files, deterministic ordering."""
```

Uses `difflib.unified_diff` over original and edited file contents, one hunk set per file, files sorted by path, `fromfile`/`tofile` prefixed `a/` / `b/`. No timestamps (empty `fromfiledate`/`tofiledate` or omitted) to keep byte-identical output.

### Report_Writer (`report/`)

```python
def write_report(
    changes: list[BreakingChange],
    impacts: list[Impact],
    fix_result: FixResult,
    patch: str,
) -> str:
    """Markdown report; includes no-impact and unfixable entries."""
```

Sections: Summary (counts by severity), Breaking Changes (each with change type, endpoint, method, field, old/new values), Impacted Files, Proposed Fixes (with `MANUAL REVIEW REQUIRED` labels for placeholder inserts; LLM alternatives labeled when applicable), and No Changes Proposed statement when the patch is empty.

### PR_Opener (`pr/`)

```python
def open_pr(
    patch: str,
    report: str,
    repo_path: Path,
    token: str | None,
    out_dir: Path,
) -> PRResult:
    """Open a PR when GITHUB_TOKEN is set (branch, commit, open PR via
    httpx against GitHub REST API); otherwise write pr-body-<dependency>.md
    locally and return its absolute path."""
```

Token set: derive the remote repo from `git remote get-url origin`, create a branch, apply the patch via `git apply`, commit, push, then `POST /repos/{owner}/{repo}/pulls` with a body assembled from the report (dependency name, old/new versions, impact summary), all through `httpx` with a 120-second total budget. Any failure (auth, repo access, other) falls back to writing the PR body file locally and reporting the failure category, without touching the repo.

Token unset (success path, not an error): write the PR body to `pr-body-paymentsapi.md` in the working/out directory and output the absolute path.

No report and no token: no action, message "no pull request content to publish".

### Web_UI (`web/`)

`app.py` exposes:

- `GET /` — serves `static/index.html` (StaticFiles for assets).
- `POST /api/analyze` — body: `{spec_v1, spec_v2, repo_path}`. Runs the pipeline (same orchestrator as the CLI) and stores the result under a run id; returns the run result as JSON: changes (with severities), impacted files, patch text, report text. Long runs: the endpoint responds with a run id immediately and `GET /api/runs/{id}` polls status (`pending | running | done | error`) so the page can show a progress indicator without reload.
- `POST /api/open-pr` — triggers the PR_Opener; returns PR URL or the local file path / error message.

`app.js` fetches these, renders the diff (a minimal inline renderer or `diff` text in a `<pre>` with added/removed line classes), disables the "Open PR" button while the opener runs, re-enables on failure, and shows an empty state with the button disabled when there are zero breaking changes. No framework, no build step, no CDN.

### CLI (`cli.py`, `__main__.py`)

```
python -m selfmaintaining --spec-v1 demo/paymentsapi_v1.yaml \
  --spec-v2 demo/paymentsapi_v2.yaml --repo demo/sample_app [--llm] [--out-dir out]
```

Prints a summary, writes `patch.diff` and `report.md` (and the PR body file) to the out dir, and exits 0 on success even when no fixes were proposed.

## Data Models

All models are frozen dataclasses in `models.py` (deterministic ordering via `sort_index` computed from fields, or explicit sort at consumption).

```python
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

@dataclass(frozen=True)
class Spec:
    location: str            # original path or URL
    document: dict           # parsed OpenAPI document

@dataclass(frozen=True)
class BreakingChange:
    change_type: ChangeType
    severity: Severity
    path: str                # endpoint path, "" for auth changes
    method: str              # HTTP method, "" for auth changes
    field: str | None        # field or parameter name
    location: str | None     # "request" | "response" | None
    old_name: str | None     # for renames
    new_name: str | None
    old_value: str | None    # old type / scheme / required-flag as text
    new_value: str | None
    replacement: str | None  # replacement field for removed fields, if any

@dataclass(frozen=True)
class Match:
    line: int                # 1-based
    text: str

@dataclass(frozen=True)
class Impact:
    file_path: str
    first_line: int
    match_count: int
    matches: tuple[Match, ...]

@dataclass(frozen=True)
class Edit:
    file_path: str
    old_text: str            # full original file content
    new_text: str            # full edited content
    rule: str                # "rename" | "replace" | "type-adapt" | "param-insert"
    change_ref: str          # BreakingChange identity (type+path+method+field)
    manual_review: bool = False

@dataclass(frozen=True)
class UnfixableChange:
    change_ref: str
    file_path: str | None
    line_range: tuple[int, int] | None
    reason: str

@dataclass(frozen=True)
class FixResult:
    edits: tuple[Edit, ...]
    unfixable: tuple[UnfixableChange, ...]
    llm_alternatives: tuple[Edit, ...]   # separate from deterministic edits
    llm_status: str | None                # failure type or None

@dataclass(frozen=True)
class PRResult:
    opened: bool
    pr_url: str | None
    body_file: str | None      # absolute path when written locally
    error: str | None
```

`RepoFiles` is a mapping `path -> content` snapshot read once before fixing; the patch is computed against this snapshot, so the tool never writes to the target repo directly (the PR flow applies the patch in a branch; local runs leave the repo untouched).

## Error Handling

Typed exceptions in `selfmaintaining/errors.py`, all carrying the offending input and reason:

- `SpecLocationError` — missing/empty/unreadable location; identifies which of the two locations is bad; the other is not loaded.
- `SpecFormatError` — invalid JSON/YAML; names the location and parse error.
- `SpecVersionError` — missing or `< 3.0.0` `openapi` field; names location and found value.
- `SpecFetchError` — URL fetch failure (connection, HTTP ≥ 400, 10 s timeout); names URL and reason.
- `RepoScanError` — inaccessible/unreadable repo path or no analyzable files; aborts scan, zero impacts.
- `FixValidationError` — internal: an edit failed validation (never surfaces; edit is reverted and recorded unfixable).
- `PRError` — PR creation failure; carries category `authentication | repo-access | unspecified`.

Rules:

- Load and validation errors abort the pipeline before any diff output; the CLI exits non-zero with the message; the web UI shows it as the run error.
- LLM failures never fail the run: after at most 2 retries within the 60 s budget the run completes deterministically and the report records the failure type (Requirement 5.4–5.6).
- PR failure never modifies the repo and always leaves the PR body file as the fallback artifact.
- No `print` in library modules; `logging` throughout. CLI prints user-facing output; the web layer logs and returns errors as JSON.
- Nothing is ever silently swallowed: every fallback (LLM→deterministic, PR→file) is recorded in the report/PRResult.

## Correctness Properties

*(This section is completed after the prework analysis below.)*

## Testing Strategy

**Dual approach**: example-based unit tests per pipeline stage, one end-to-end test on the demo fixtures, and Hypothesis property tests for the pure logic (differ, fixer, patcher determinism). No network in any test: URL fetches, the GitHub API, and the Anthropic API are mocked (the Anthropic SDK is never even imported in tests — a fake client object is injected into the LLM code path).

- **Unit, per stage** (`tests/test_*.py`): loader (valid JSON/YAML, URL via mocked httpx, each error class, version gate); differ (one example per change type and severity, widening exemption, param became-optional no-change, v2 additions no-change, auth change); scanner (extension filtering, line numbers, zero-match case, inaccessible repo); fixer (each rewrite rule per language, placeholder types, unfixable type pairs, comment/string-literal exclusion); patcher (hunk per file, empty patch); report (all sections, MANUAL REVIEW labels, no-impact entries); PR (no token → file + path, token → mocked httpx, failure categories); web (analyze endpoint happy path, empty state, open-pr endpoints via FastAPI TestClient).
- **End-to-end** (`test_e2e_demo.py`): run the full flow on `/demo` with a `tmp_path` copy of the sample app; assert concrete outputs: expected change set, impacted files, patch contains the expected rewrites, report text, full flow under 60 s (wall clock).
- **Property-based** (`test_properties.py`, Hypothesis, ≥100 examples each, each test tagged `Feature: self-maintaining-apis, Property N: <text>`): the properties listed in Correctness Properties — diff soundness, v2-addition non-breaking, fix safety (parse after edit, no old-name references after rename), determinism (identical patch bytes on repeated runs), placeholder typing, no-impact completeness. Generators produce synthetic OpenAPI spec pairs and small source files; performance smoke generates a 1,000-file synthetic repo in `tmp_path` and bounds the scanner at 30 s.
- **Environment**: all tests run with no `ANTHROPIC_API_KEY` and no `GITHUB_TOKEN` (enforced by an autouse fixture that clears them); LLM paths use a stub client asserting fallback.
- **Type/lint**: `ruff` + `black` clean; `mypy` on core modules.
