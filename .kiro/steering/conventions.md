---
name: conventions
description: Code style, testing conventions, and the no-API-key default-mode rule
inclusion: always
---

# Conventions

## Code style (Python)
- PEP 8; format with `ruff format`/`black`, lint with `ruff`.
- Type-hint all public functions; run `mypy` on core modules.
- Small, pure, unit-testable functions for diff/scan/fix logic.
- No `print()` in library code — use `logging`; the CLI may print user-facing output.
- Typed exceptions with descriptive messages (name the invalid input and reason); never swallow exceptions silently.
- Docstrings: concise, Google style, on public modules/classes.

## Code style (JavaScript)
- Plain ES2020+; `const`/`let` only, no `var`; no framework or build step.
- Fetch JSON from the backend; update the DOM without page reloads.

## General
- No secrets in code or logs; config from environment / `.env` (see `.env.example`).
- Determinism: the core pipeline (diff → scan → fix → patch → report) produces byte-identical output on identical input — no timestamps or randomness in patches/reports.
- Modules under ~300 lines where practical.

## Testing
- pytest, single-shot runs only (never watch mode in agent/CI contexts). Tests in `tests/test_*.py`, mirroring package structure.
- Tiers: unit tests per pipeline stage; one end-to-end test on the `/demo` fixtures; hypothesis property tests for Spec_Differ (breaking-change soundness) and Fix_Generator (rename safety, determinism).
- No network in tests: mock URL fetches, the GitHub API, and the Anthropic API. The suite must pass with a clean environment.
- LLM-mode tests use a stub client and assert fallback to deterministic fixes on failure.
- PR tests: with `GITHUB_TOKEN` unset, assert the PR body is written to a file and the path reported; mock the API for the token-set path.
- Performance smoke: demo e2e flow under 60 seconds; scanner under 30 seconds for 1000 synthetic files (`tmp_path`, never the real workspace).

## Default mode never requires an API key or network (HARD RULE)
1. The default (deterministic) mode must complete the entire flow — spec diff, repo scan, fixes, unified-diff patch, report, PR body file, and web UI — **without any API key, token, or third-party network access**.
2. Never import `anthropic` (or any LLM SDK) at module load time; import lazily inside the LLM path, only when `ANTHROPIC_API_KEY` is set and the user explicitly enabled LLM mode.
3. LLM mode is strictly optional and additive; on any failure it falls back to deterministic fixes.
4. `GITHUB_TOKEN` only enables opening a real PR. Without it, writing the PR body to a local file is a success path, not an error.
5. Never prompt for, block on, or warn about missing credentials in default mode.
6. URL spec fetching (user-supplied URL) is the only network call permitted in default mode.
