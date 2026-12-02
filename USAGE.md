# How Kiro was used

This project was built with two tools: **Kiro** for planning and project rules, and **Claude Code**
(running in a terminal) for implementation. This file records the split honestly.

## What Kiro generated (everything under `.kiro/`)

| Artifact | Path | Notes |
|---|---|---|
| Requirements | `.kiro/specs/self-maintaining-apis/requirements.md` | 10 requirements with acceptance criteria |
| Design | `.kiro/specs/self-maintaining-apis/design.md` | Module layout, interfaces, data models, error and testing strategy |
| Task plan | `.kiro/specs/self-maintaining-apis/tasks.md` | 15 tasks with a dependency graph |
| Steering | `.kiro/steering/tech.md`, `structure.md`, `conventions.md` | Stack, folder layout, code and testing rules, and the no-API-key rule |
| Agent hook | `.kiro/hooks/run-tests-on-save.json` | Configured to run `pytest` when a Python file in `src/` or `tests/` is saved |

The spec prompt and the hook's field values were drafted with Claude Code's help, then entered into
Kiro by the author. Kiro's agent wrote the spec and steering documents.

## What Claude Code wrote

Demo fixtures, the web UI, documentation, deploy config, and the source and tests for tasks 1-13.
Claude Code implemented those tasks and ticked the checkboxes.

## Task 14: written with both

When the demo showed that patched code still called `/v1`, the author used Kiro to add Requirement
10 and tasks 14-15, then ran task 14 with Kiro's agent. Kiro drafted base URL detection,
version-segment matching, the rewrite rule and tests, as a separate flow beside the pipeline. While
doing so it also rewrote shared files, so the run was cancelled before it finished. Claude Code then
kept the detection and rewrite logic, wired it into the existing differ, scanner, fixer and report,
dropped the separate flow, rewrote the tests and ticked tasks 14-15.

## How the Kiro spec shaped the code

- **The spec was the contract.** Module layout, function signatures, dataclasses, exception types
  and the PR fallback behaviour follow `design.md`. Tests are written against the acceptance
  criteria in `requirements.md`.
- **Steering became enforced behaviour.** The no-API-key hard rule in `conventions.md` led to the
  lazy `anthropic` import, tests that run with credentials removed, and a test asserting the SDK is
  never loaded in default mode. Its determinism rule led to byte-identical output tests.
- **Layout came from steering.** `structure.md` and `tech.md` set the `src/selfmaintaining/`
  packages and the no-framework, no-build-step web page.
- **Property tests came from the plan.** `conventions.md` and `tasks.md` asked for Hypothesis tests
  of diff soundness, fix safety and determinism.

## Verified against real GitHub

The PR flow opened
[a real pull request](https://github.com/kdhanesh/selfmaintaining-demo-shop/pull/1) on a small
demo repository.

## Where the build departed from the spec and steering

- `Impact` carries `change_refs`, so each fix and report entry can be traced to its change.
- A newly added required parameter counts as breaking, not only optional-to-required.
- The fixer also rewrites string literals that are exactly a field name used as a key.
- Added after the plan: the API-key-to-bearer rewrite, a replacement hint for removed endpoints,
  recorded LLM suggestions for key-free demos, and path and URL limits on the web API.
- The PR flow is stricter than designed (clean tree required, only patched files committed).
- `structure.md` asks for tests in folders mirroring the package; they are flat `tests/test_*.py`.

## About the video

Claude Code assembled the video: it recorded the live site with a headless browser and added an
AI-generated narration (ElevenLabs). The Kiro view in it is the author's own screenshot.

## About the LLM suggestions in the demo

No Anthropic API key was used. The suggestions shown without a key are stored in
`demo/llm_fixtures/`, were authored by Claude Code during development, and are labelled as recorded
in the UI and report. The live LLM path is tested with a stub client only; it has not been run
against the real API.
