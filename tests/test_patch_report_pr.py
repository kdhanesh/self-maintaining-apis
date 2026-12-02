from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from selfmaintaining.models import Edit, FixResult, UnfixableChange
from selfmaintaining.patcher.patcher import build_patch, net_changes
from selfmaintaining.pipeline import run_pipeline
from selfmaintaining.pr.opener import open_pr
from selfmaintaining.report.writer import MANUAL, write_report

DEMO = Path(__file__).resolve().parent.parent / "demo"
V1, V2, APP = (
    str(DEMO / "paymentsapi_v1.yaml"),
    str(DEMO / "paymentsapi_v2.yaml"),
    DEMO / "sample_app",
)


def _edit(path: str, old: str, new: str, **kw) -> Edit:
    return Edit(path, old, new, kw.pop("rule", "rename"), "ref", **kw)


# ------------------------------------------------------------------ patcher
def test_empty_patch_when_no_edits() -> None:
    assert build_patch(FixResult()) == ""
    assert build_patch(FixResult(edits=(_edit("a.py", "x\n", "x\n"),))) == ""


def test_patch_chains_edits_sorts_files_and_has_no_timestamps() -> None:
    res = FixResult(
        edits=(
            _edit("b.py", "1\n2\n", "1\nTWO\n"),
            _edit("a.py", "x\n", "y\n"),
            _edit("b.py", "1\nTWO\n", "ONE\nTWO\n"),
        )
    )
    assert net_changes(res.edits)["b.py"] == ("1\n2\n", "ONE\nTWO\n")
    patch = build_patch(res)
    assert patch.index("a/a.py") < patch.index("a/b.py")
    assert "--- a/b.py\n+++ b/b.py\n" in patch  # no tab/date suffix
    assert patch.count("@@") == 4  # one hunk per file, two markers each


def test_patch_handles_missing_trailing_newline() -> None:
    assert "\\ No newline at end of file" in build_patch(
        FixResult(edits=(_edit("a.py", "x", "y"),))
    )


# ------------------------------------------------------------------ report
def test_report_sections_and_manual_labels() -> None:
    result = run_pipeline(V1, V2, APP)
    r = result.report
    for section in (
        "## Summary",
        "## Breaking changes",
        "## Impacted files",
        "## Proposed fixes",
        "## Needs manual work",
        "## Patch",
    ):
        assert section in r
    assert MANUAL in r
    assert "Possible replacement: `POST /refunds`" in r
    assert "No usages found in the target repository." in r  # the added BearerAuth scheme
    assert "```diff" in r


def test_report_without_changes() -> None:
    r = write_report([], [], FixResult(), "")
    assert "No breaking changes detected" in r and r.count("No changes proposed.") == 2


def test_report_unfixable_formatting() -> None:
    fx = FixResult(unfixable=(UnfixableChange("r", "a.py", (3, 5), "because"),))
    assert "`a.py` lines 3-5: because" in write_report([], [], fx, "")


# ------------------------------------------------------------------ PR opener
def test_no_token_writes_body_file_and_reports_path(tmp_path: Path) -> None:
    res = open_pr("patch", "BODY", None, None, tmp_path / "out", api_name="Payments API")
    assert not res.opened and res.error is None
    assert Path(res.body_file).is_absolute() and Path(res.body_file).read_text() == "BODY"
    assert res.body_file.endswith("pr-body-payments-api.md")


def test_no_content_no_token_does_nothing(tmp_path: Path) -> None:
    res = open_pr("", "", None, None, tmp_path)
    assert res.message == "no pull request content to publish" and not list(tmp_path.iterdir())


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo_with_remote(tmp_path: Path) -> Path:
    remote = tmp_path / "owner" / "demo.git"
    remote.mkdir(parents=True)
    _git(remote, "init", "-q", "--bare")
    work = tmp_path / "work"
    shutil.copytree(APP, work, ignore=shutil.ignore_patterns("__pycache__"))
    _git(work, "init", "-q", "-b", "main")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    _git(work, "remote", "add", "origin", f"file://{remote}")
    return work


def test_token_flow_branch_commit_push_and_api_call(
    repo_with_remote: Path, tmp_path: Path, monkeypatch
) -> None:
    result = run_pipeline(V1, V2, repo_with_remote)
    calls = {}

    def fake_post(url, **kw):
        calls.update(url=url, **kw)
        return httpx.Response(
            201,
            json={"html_url": "https://github.com/owner/demo/pull/7"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    res = open_pr(
        result.patch,
        result.pr_body,
        repo_with_remote,
        "tok",
        tmp_path / "out",
        api_name="PaymentsAPI",
    )
    assert res.opened and res.pr_url.endswith("/pull/7")
    assert calls["url"] == "https://api.github.com/repos/owner/demo/pulls"
    assert (
        calls["json"]["head"] == "selfmaintaining/paymentsapi-api-update"
        and calls["json"]["base"] == "main"
    )
    assert "tok" not in str(calls["json"])
    assert "selfmaintaining/paymentsapi-api-update" in _git(
        tmp_path / "owner" / "demo.git", "branch", "--list"
    )


@pytest.mark.parametrize(
    "status,category",
    [(401, "authentication"), (403, "authentication"), (404, "repo-access"), (500, "unspecified")],
)
def test_token_flow_api_failure_falls_back_and_restores_repo(
    repo_with_remote, tmp_path, monkeypatch, status, category
) -> None:
    result = run_pipeline(V1, V2, repo_with_remote)
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(status, json={}, request=httpx.Request("POST", url)),
    )
    res = open_pr(
        result.patch,
        result.pr_body,
        repo_with_remote,
        "tok",
        tmp_path / "out",
        api_name="PaymentsAPI",
    )
    assert not res.opened and res.error.startswith(category) and Path(res.body_file).exists()
    assert _git(repo_with_remote, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(repo_with_remote, "status", "--porcelain") == ""
    assert "selfmaintaining" not in _git(repo_with_remote, "branch", "--list")
    remote = repo_with_remote.parent / "owner" / "demo.git"
    assert _git(remote, "branch", "--list") == ""  # pushed branch removed again


def test_token_with_non_git_repo_falls_back(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    res = open_pr("some patch", "BODY", plain, "tok", tmp_path / "out")
    assert not res.opened and res.error and Path(res.body_file).read_text() == "BODY"


# ------------------------------------------------------------------ pipeline / determinism
def test_pipeline_is_deterministic_and_patch_applies_cleanly(tmp_path: Path) -> None:
    a, b = run_pipeline(V1, V2, APP), run_pipeline(V1, V2, APP)
    assert (a.patch, a.report, a.pr_body) == (b.patch, b.report, b.pr_body)
    work = tmp_path / "app"
    shutil.copytree(APP, work, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "p.diff").write_text(a.patch)
    _git(work, "init", "-q")
    _git(work, "apply", "--check", str(tmp_path / "p.diff"))
    _git(work, "apply", str(tmp_path / "p.diff"))
    assert "customer_ref" in (work / "payments_client.py").read_text()


def test_pipeline_never_touches_target_repo(tmp_path: Path) -> None:
    snapshot = lambda: {p.name: p.read_text() for p in APP.iterdir() if p.is_file()}  # noqa: E731
    before = snapshot()
    run_pipeline(V1, V2, APP, out_dir=tmp_path)
    assert before == snapshot()
    assert (tmp_path / "patch.diff").exists() and (tmp_path / "report.md").exists()
