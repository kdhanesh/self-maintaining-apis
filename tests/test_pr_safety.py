"""The PR flow must only ever commit the patched files, and must not disturb local work."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from selfmaintaining.pipeline import run_pipeline
from selfmaintaining.pr.opener import open_pr

DEMO = Path(__file__).resolve().parent.parent / "demo"
V1, V2 = str(DEMO / "paymentsapi_v1.yaml"), str(DEMO / "paymentsapi_v2.yaml")
BRANCH = "selfmaintaining/api-api-update"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture(autouse=True)
def _fake_github(monkeypatch) -> None:
    def post(url, **kw):
        body = {"html_url": "https://github.com/owner/demo/pull/1"}
        return httpx.Response(201, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)


def _make_repo(tmp_path: Path, subdir: str = "") -> tuple[Path, Path, Path]:
    remote = tmp_path / "owner" / "demo.git"
    remote.mkdir(parents=True)
    _git(remote, "init", "-q", "--bare")
    work = tmp_path / "work"
    app = work / subdir if subdir else work
    shutil.copytree(DEMO / "sample_app", app, ignore=shutil.ignore_patterns("__pycache__"))
    _git(work, "init", "-q", "-b", "main")
    _git(work, "config", "user.name", "t")
    _git(work, "config", "user.email", "t@t")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "init")
    _git(work, "remote", "add", "origin", f"file://{remote}")
    return work, app, remote


def _open(app: Path, tmp_path: Path):
    result = run_pipeline(V1, V2, app)
    return open_pr(result.patch, result.pr_body, app, "tok", tmp_path / "out")


def test_untracked_files_are_never_committed(tmp_path: Path) -> None:
    work, app, remote = _make_repo(tmp_path)
    (work / ".env").write_text("SECRET=do-not-push\n")
    res = _open(app, tmp_path)
    assert res.opened, res.error
    pushed = _git(remote, "show", "--name-only", "--format=", BRANCH).splitlines()
    assert sorted(pushed) == ["checkout.js", "payments_client.py"]
    assert (work / ".env").exists()


def test_uncommitted_changes_abort_without_touching_anything(tmp_path: Path) -> None:
    work, app, remote = _make_repo(tmp_path)
    (work / "checkout.js").write_text("// my unsaved work\n", encoding="utf-8")
    result = run_pipeline(V1, V2, DEMO / "sample_app")
    res = open_pr(result.patch, result.pr_body, app, "tok", tmp_path / "out")
    assert not res.opened and "uncommitted" in res.error
    assert (work / "checkout.js").read_text() == "// my unsaved work\n"
    assert _git(remote, "branch", "--list") == ""


def test_target_in_a_subdirectory_of_the_git_repo(tmp_path: Path) -> None:
    work, app, remote = _make_repo(tmp_path, subdir="services/shop")
    res = _open(app, tmp_path)
    assert res.opened, res.error
    pushed = _git(remote, "show", "--name-only", "--format=", BRANCH).splitlines()
    assert sorted(pushed) == ["services/shop/checkout.js", "services/shop/payments_client.py"]


def test_success_returns_user_to_their_original_branch(tmp_path: Path) -> None:
    work, app, _ = _make_repo(tmp_path)
    assert _open(app, tmp_path).opened
    assert _git(work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(work, "status", "--porcelain") == ""
