from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from conftest import BARE_ENV

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.differ.loader import load_specs
from selfmaintaining.fixer.deterministic import generate_fixes
from selfmaintaining.fixer.llm import recorded_alternatives, refine_with_llm
from selfmaintaining.patcher.patcher import build_patch
from selfmaintaining.scanner.scanner import load_repo_files, scan_repo

DEMO = Path(__file__).resolve().parent.parent / "demo"


def _setup():
    v1, v2 = load_specs(str(DEMO / "paymentsapi_v1.yaml"), str(DEMO / "paymentsapi_v2.yaml"))
    changes = diff_specs(v1, v2)
    impacts = scan_repo(DEMO / "sample_app", changes)
    files = load_repo_files(DEMO / "sample_app", [i.file_path for i in impacts])
    return changes, impacts, files, generate_fixes(changes, impacts, files)


class StubClient:
    """Stands in for anthropic.Anthropic: the SDK is never imported in tests."""

    def __init__(self, behaviour) -> None:
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)
        self._behaviour = behaviour

    def _create(self, **kw):
        self.calls.append(kw)
        return self._behaviour(kw)


def _reply(text: str, stop: str = "end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])


def test_valid_suggestion_becomes_labelled_alternative_and_keeps_deterministic_fixes() -> None:
    changes, impacts, files, fixes = _setup()
    stub = StubClient(lambda kw: _reply("```python\nx = 1\n```"))
    out = refine_with_llm(changes, impacts, files, fixes, client=stub)
    assert out.edits == fixes.edits  # deterministic result untouched
    (alt,) = out.llm_alternatives
    assert alt.rule == "llm" and alt.manual_review and alt.new_text == "x = 1\n"
    assert stub.calls[0]["model"] == "claude-opus-5-5"
    assert "temperature" not in stub.calls[0] and stub.calls[0]["messages"][0]["role"] == "user"
    assert build_patch(out) == build_patch(fixes)  # alternatives never leak into the main patch


def test_invalid_syntax_is_rejected() -> None:
    changes, impacts, files, fixes = _setup()
    out = refine_with_llm(
        changes,
        impacts,
        files,
        fixes,
        client=StubClient(lambda kw: _reply("```python\ndef (:\n```")),
    )
    assert not out.llm_alternatives and "rejected" in out.llm_status


def test_api_failure_falls_back_to_deterministic() -> None:
    changes, impacts, files, fixes = _setup()

    def boom(kw):
        raise TimeoutError("slow")

    out = refine_with_llm(changes, impacts, files, fixes, client=StubClient(boom))
    assert out.edits == fixes.edits and not out.llm_alternatives
    assert "TimeoutError" in out.llm_status


def test_refusal_truncation_and_empty_output_are_recorded() -> None:
    changes, impacts, files, fixes = _setup()
    for reply, needle in [
        (_reply("", "refusal"), "declined"),
        (_reply("```python\nx=1\n```", "max_tokens"), "cut off"),
        (_reply("no code here"), "empty or unparsable"),
    ]:
        out = refine_with_llm(
            changes, impacts, files, fixes, client=StubClient(lambda kw, r=reply: r)
        )
        assert not out.llm_alternatives and needle in out.llm_status


def test_nothing_to_refine_makes_no_call() -> None:
    changes, impacts, files, fixes = _setup()
    stub = StubClient(lambda kw: _reply("```python\nx\n```"))
    clean = type(fixes)(edits=fixes.edits, unfixable=())
    out = refine_with_llm(changes, impacts, files, clean, client=stub)
    assert not stub.calls and "nothing left" in out.llm_status


def test_missing_sdk_is_reported_not_raised(monkeypatch) -> None:
    changes, impacts, files, fixes = _setup()
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import anthropic -> ImportError
    out = refine_with_llm(changes, impacts, files, fixes)
    assert "unavailable" in out.llm_status and out.edits == fixes.edits


def test_recorded_suggestion_matches_current_source_and_is_valid() -> None:
    _, _, files, _ = _setup()
    (alt,) = recorded_alternatives(DEMO / "sample_app", files)
    assert alt.file_path == "payments_client.py" and "/refunds" in alt.new_text
    assert "legacy_flag" not in alt.new_text and "authored by Claude Code" in alt.note


def test_stale_recorded_suggestion_is_ignored(tmp_path: Path) -> None:
    proj = tmp_path / "p"
    shutil.copytree(
        DEMO / "sample_app", proj / "sample_app", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(DEMO / "llm_fixtures", proj / "llm_fixtures")
    files = {
        "payments_client.py": (proj / "sample_app" / "payments_client.py").read_text()
        + "# edited\n"
    }
    assert recorded_alternatives(proj / "sample_app", files) == ()
    index = json.loads((proj / "llm_fixtures" / "index.json").read_text())
    assert (
        index[0]["source_sha256"]
        != hashlib.sha256(files["payments_client.py"].encode()).hexdigest()
    )


def test_default_mode_never_imports_anthropic_even_with_llm_flag(tmp_path: Path) -> None:
    code = (
        "import sys, os; os.environ.pop('ANTHROPIC_API_KEY', None); from selfmaintaining.cli import main; "
        f"main(['--spec-v1','{DEMO}/paymentsapi_v1.yaml','--spec-v2','{DEMO}/paymentsapi_v2.yaml',"
        f"'--repo','{DEMO}/sample_app','--llm','--out-dir','{tmp_path}']); "
        "assert 'anthropic' not in sys.modules"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=BARE_ENV
    )
    assert done.returncode == 0, done.stderr
