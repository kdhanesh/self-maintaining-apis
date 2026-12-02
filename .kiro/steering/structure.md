---
name: structure
description: Folder layout for the repository
inclusion: always
---

# Project Structure

```
src/selfmaintaining/        # package root (src/ layout, installed editable)
    differ/                 # OpenAPI spec loading + breaking-change diff
    scanner/                # repo usage scan (Python + JS)
    fixer/                  # deterministic fixes + optional LLM mode
    report/                 # patch + human-readable report writers
    pr/                     # GitHub PR opening / PR body file fallback
    web/                    # FastAPI app + static single-page UI
    cli.py                  # `python -m selfmaintaining` entry point
tests/                      # pytest suite (unit + e2e + hypothesis)
demo/                       # PaymentsAPI v1/v2 spec pair + sample app using v1
docs/                       # usage docs, demo walkthrough
requirements.txt
requirements-dev.txt
.env.example
```

## Rules
- New runtime code goes under `src/selfmaintaining/`, never top-level modules.
- `demo/` is self-contained fixtures only: two OpenAPI specs (JSON or YAML) and a small sample app written against v1; no code shared with `src/`.
- `tests/` mirrors the package structure (`tests/differ/...`, `tests/scanner/...`, etc.).
- Build/entry: `pip install -e .` exposes the CLI and `uvicorn` serves the web UI.
