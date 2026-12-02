"""Shared fixtures. Every test runs with a clean environment: no API keys, no tokens."""

from __future__ import annotations

from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parent.parent / "src")
# A deliberately bare environment for subprocess tests: no API keys, no tokens.
BARE_ENV = {"PATH": "/usr/bin:/bin", "PYTHONPATH": SRC}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
