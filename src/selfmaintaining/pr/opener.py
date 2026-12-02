"""Open a GitHub pull request, or write the PR body to a local file (the no-token success path)."""

from __future__ import annotations

import base64
import logging
import os
import re
import subprocess
import time
from pathlib import Path

import httpx

from selfmaintaining.errors import PRError
from selfmaintaining.models import PRResult

log = logging.getLogger(__name__)
BUDGET_S = 120.0
_REMOTE_RE = re.compile(r"[:/]([^/:\s]+)/([^/\s]+?)(?:\.git)?/?$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "api"


def write_body_file(body: str, out_dir: Path, api_name: str) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = (out_dir / f"pr-body-{_slug(api_name)}.md").resolve()
    path.write_text(body, encoding="utf-8")
    return path


class _Git:
    def __init__(self, repo: Path, token: str, deadline: float) -> None:
        self.repo, self.deadline = repo, deadline
        self.env = dict(os.environ)
        self.env["GIT_TERMINAL_PROMPT"] = "0"
        # Token reaches git through the environment, never argv, and only for github.com.
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        self.env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
            GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
        )

    def run(self, *args: str, stdin: str | None = None) -> str:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise PRError("unspecified", "time budget of 120s exhausted")
        try:
            done = subprocess.run(
                ["git", "-C", str(self.repo), *args],
                input=stdin,
                capture_output=True,
                text=True,
                env=self.env,
                timeout=remaining,
            )
        except subprocess.TimeoutExpired as exc:
            raise PRError("unspecified", "git command timed out") from exc
        if done.returncode != 0:
            err = (done.stderr or done.stdout).strip()
            category = (
                "authentication"
                if re.search(r"auth|credential|403|401", err, re.I)
                else (
                    "repo-access"
                    if re.search(r"not found|404|permission|denied", err, re.I)
                    else "unspecified"
                )
            )
            raise PRError(category, f"git {args[0]} failed: {err[:300]}")
        return done.stdout.strip()


def _owner_repo(url: str) -> tuple[str, str]:
    m = _REMOTE_RE.search(url.strip())
    if not m:
        raise PRError("repo-access", f"cannot read owner/repo from the origin remote: {url!r}")
    return m.group(1), m.group(2)


def _category_for_status(status: int) -> str:
    return (
        "authentication"
        if status in (401, 403)
        else "repo-access"
        if status in (404, 422)
        else "unspecified"
    )


def open_pr(
    patch: str,
    body: str,
    repo_path: Path | str | None,
    token: str | None,
    out_dir: Path | str,
    *,
    api_name: str = "api",
    title: str | None = None,
    branch: str | None = None,
    api_base: str = "https://api.github.com",
) -> PRResult:
    """Open a PR when `token` is set; otherwise (or on any failure) write the PR body to a file."""
    out_dir = Path(out_dir)
    if not patch and not body:
        return PRResult(message="no pull request content to publish")
    title = title or f"Update {api_name} integration for API changes"

    def fallback(error: str | None) -> PRResult:
        path = write_body_file(body, out_dir, api_name)
        msg = f"PR body written to {path}"
        return PRResult(opened=False, body_file=str(path), error=error, message=msg)

    if not token:
        return fallback(None)  # success path, not an error
    if not patch or repo_path is None:
        return fallback(
            "nothing to commit: the patch is empty" if not patch else "no repository path"
        )

    deadline = time.monotonic() + BUDGET_S
    repo = Path(repo_path)
    git = _Git(repo, token, deadline)
    branch = branch or f"selfmaintaining/{_slug(api_name)}-api-update"
    original = ""
    created = pushed = False
    try:
        owner, name = _owner_repo(git.run("remote", "get-url", "origin"))
        original = git.run("rev-parse", "--abbrev-ref", "HEAD")
        # Never sweep the user's own work into the commit (or lose it on rollback).
        if git.run("status", "--porcelain", "--untracked-files=no"):
            raise PRError(
                "unspecified", "repository has uncommitted changes; commit or stash first"
            )
        prefix = git.run("rev-parse", "--show-prefix")  # non-empty if repo_path is a subfolder
        git.run("checkout", "-b", branch)
        created = True
        apply_args = ["apply", "--index", "--whitespace=nowarn"]  # stages only patched files
        if prefix:
            apply_args.append(f"--directory={prefix}")
        git.run(*apply_args, "-", stdin=patch)
        git.run(
            "-c",
            "user.name=Self-Maintaining APIs",
            "-c",
            "user.email=noreply@selfmaintaining.invalid",
            "commit",
            "-m",
            title,
        )
        git.run("push", "-u", "origin", branch)
        pushed = True
        timeout = max(1.0, deadline - time.monotonic())
        resp = httpx.post(
            f"{api_base}/repos/{owner}/{name}/pulls",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json={"title": title, "head": branch, "base": original, "body": body},
            timeout=timeout,
        )
        if resp.status_code >= 400:
            raise PRError(
                _category_for_status(resp.status_code), f"GitHub API returned {resp.status_code}"
            )
        url = resp.json().get("html_url")
        git.run("checkout", original)  # leave the user where they started
        return PRResult(opened=True, pr_url=url, message="pull request opened")
    except (PRError, httpx.HTTPError) as exc:
        err = exc if isinstance(exc, PRError) else PRError("unspecified", str(exc))
        log.warning("PR creation failed: %s", err)
        if created and original:  # leave the user's checkout as we found it
            try:
                git.run("checkout", "-f", original)  # safe: the tree was clean before
                git.run("branch", "-D", branch)
                if pushed:
                    git.run("push", "origin", "--delete", branch)
            except PRError:
                log.warning("could not restore branch %s", original)
        result = fallback(f"{err.category}: {err.reason}")
        return result
