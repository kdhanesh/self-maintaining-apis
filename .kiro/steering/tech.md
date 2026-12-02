---
name: tech
description: Technology stack for the self-maintaining-apis tool
inclusion: always
---

# Technology

## Language & Runtime
- Python 3.11+ with modern typing (`list[str]`, `X | None`, no `typing.List`).
- Package management: `pip` with `requirements.txt` (runtime) and `requirements-dev.txt` (dev tools).

## Backend
- **FastAPI** for the web UI and API endpoints.
- Web UI is a single page: one HTML page plus **plain HTML/JS** — no frontend framework, no build step (no npm/webpack/CDN dependency for core function). DOM updates via `fetch` against the FastAPI backend, no full page reloads.

## Core libraries
- OpenAPI parsing: `pyyaml` and stdlib `json` — no heavyweight frameworks.
- Patch generation: stdlib `difflib` (unified diff), `unidiff` for parsing in tests.
- GitHub PR creation: GitHub REST API via `httpx` (no heavy SDK).
- LLM mode (optional): `anthropic` SDK, imported lazily inside the LLM code path only, and only when `ANTHROPIC_API_KEY` is set.
- Test framework: **pytest** (+ `hypothesis` for property-based tests).

## Tooling
- Format with `ruff format` (or `black`), lint with `ruff`, type-check core modules with `mypy`/`pyright`.
- CLI entry point: `python -m selfmaintaining`; web UI via `uvicorn`.
