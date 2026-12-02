from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import BARE_ENV

from selfmaintaining.cli import main

DEMO = Path(__file__).resolve().parent.parent / "demo"
ARGS = [
    "--spec-v1",
    str(DEMO / "paymentsapi_v1.yaml"),
    "--spec-v2",
    str(DEMO / "paymentsapi_v2.yaml"),
    "--repo",
    str(DEMO / "sample_app"),
]


def test_cli_deterministic_run_in_clean_env(tmp_path: Path, capsys) -> None:
    assert main([*ARGS, "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "impacted files   : 2" in out
    assert "breaking changes : 10 (4 critical, 6 major)" in out
    assert (tmp_path / "patch.diff").read_text().startswith("diff --git")
    assert list(tmp_path.glob("pr-body-*.md"))


def test_cli_repeated_runs_are_byte_identical(tmp_path: Path) -> None:
    for name in ("one", "two"):
        assert main([*ARGS, "--out-dir", str(tmp_path / name)]) == 0
    for f in ("patch.diff", "report.md"):
        assert (tmp_path / "one" / f).read_bytes() == (tmp_path / "two" / f).read_bytes()


def test_cli_bad_input_exits_nonzero_with_message(tmp_path: Path, capsys) -> None:
    code = main(["--spec-v1", str(tmp_path / "nope.yaml"), *ARGS[2:], "--out-dir", str(tmp_path)])
    assert code == 2 and "nope.yaml" in capsys.readouterr().err


def test_cli_llm_flag_without_key_and_without_fixtures_notes_it(tmp_path: Path) -> None:
    import shutil

    app = tmp_path / "proj" / "sample_app"  # no sibling llm_fixtures/ here
    shutil.copytree(DEMO / "sample_app", app, ignore=shutil.ignore_patterns("__pycache__"))
    args = [*ARGS[:4], "--repo", str(app)]
    assert main([*args, "--llm", "--out-dir", str(tmp_path / "out")]) == 0
    assert "ANTHROPIC_API_KEY is not set" in (tmp_path / "out" / "report.md").read_text()


def test_cli_llm_flag_without_key_shows_recorded_suggestions_clearly_labelled(
    tmp_path: Path,
) -> None:
    assert main([*ARGS, "--llm", "--out-dir", str(tmp_path)]) == 0
    report = (tmp_path / "report.md").read_text()
    assert "no live API call was made" in report and "LLM-assisted alternatives" in report
    assert "authored by Claude Code during development" in report


def test_entry_point_subprocess_without_any_keys(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "selfmaintaining", *ARGS, "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        env=BARE_ENV,
    )
    assert done.returncode == 0, done.stderr
    assert "anthropic" not in done.stdout.lower()


def test_default_mode_never_imports_anthropic(tmp_path: Path) -> None:
    code = (
        "import sys; from selfmaintaining.cli import main; "
        f"main({ARGS!r} + ['--out-dir', {str(tmp_path)!r}]); "
        "assert 'anthropic' not in sys.modules, 'anthropic imported in default mode'"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=BARE_ENV
    )
    assert done.returncode == 0, done.stderr
