"""FastAPI app: one page, three JSON endpoints, same pipeline as the CLI.

Safe by default for a public host: specs and repos must live under an allowed root
(default: the bundled `demo/`), URLs are refused unless SELFMAINT_ALLOW_URLS=1, and real
PRs are only opened when SELFMAINT_ALLOW_REAL_PR=1 *and* GITHUB_TOKEN is set.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from selfmaintaining.errors import SelfMaintainingError
from selfmaintaining.fixer.llm import recorded_available
from selfmaintaining.models import FixResult, PipelineResult, group_changes
from selfmaintaining.patcher.patcher import build_patch
from selfmaintaining.pipeline import run_pipeline
from selfmaintaining.pr.opener import open_pr

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
MAX_RUNS = 50


def project_root() -> Path:
    env = os.environ.get("SELFMAINT_ROOT")
    return Path(env).resolve() if env else Path(__file__).resolve().parents[3]


def allowed_roots() -> list[Path]:
    raw = os.environ.get("SELFMAINT_ALLOWED_ROOTS")
    if raw:
        return [Path(p).expanduser().resolve() for p in raw.split(os.pathsep) if p]
    return [(project_root() / "demo").resolve()]


class AnalyzeRequest(BaseModel):
    spec_v1: str
    spec_v2: str
    repo_path: str
    llm: bool = False


class OpenPRRequest(BaseModel):
    run_id: str


def _resolve_local(value: str, what: str) -> str:
    """Map a user-supplied path to an absolute path inside an allowed root, or refuse."""
    p = Path(value).expanduser()
    if not p.is_absolute():
        p = project_root() / p
    p = p.resolve()
    if not any(p == r or r in p.parents for r in allowed_roots()):
        raise HTTPException(
            400, f"{what} must be inside an allowed directory (the bundled demo/ by default)"
        )
    return str(p)


def _resolve_spec(value: str, which: str) -> str:
    value = (value or "").strip()
    if value.lower().startswith(("http://", "https://")):
        if os.environ.get("SELFMAINT_ALLOW_URLS") != "1":
            raise HTTPException(
                400, f"{which}: URLs are disabled on this server (set SELFMAINT_ALLOW_URLS=1)"
            )
        return value
    if not value:
        raise HTTPException(400, f"{which}: location is missing or empty")
    return _resolve_local(value, which)


def serialize(result: PipelineResult) -> dict[str, Any]:
    by_ref: dict[str, list[str]] = {}
    for impact in result.impacts:
        for ref in impact.change_refs:
            by_ref.setdefault(ref, []).append(impact.file_path)
    groups = []
    for rep, members in group_changes(result.changes):
        groups.append(
            {
                "severity": rep.severity.value,
                "type": rep.change_type.value,
                "title": rep.describe(multi_endpoint=len({m.path for m in members if m.path}) > 1),
                "endpoints": sorted({f"{m.method} {m.path}" for m in members if m.path}),
                "field": rep.field,
                "old": rep.old_value,
                "new": rep.new_value,
                "replacement": rep.replacement,
                "files": sorted({f for m in members for f in by_ref.get(m.ref, [])}),
            }
        )
    return {
        "api_name": result.api_name,
        "version_from": result.version_from,
        "version_to": result.version_to,
        "changes": groups,
        "change_count": len(result.changes),
        "impacts": [
            {
                "file": i.file_path,
                "match_count": i.match_count,
                "matches": [{"line": m.line, "text": m.text} for m in i.matches],
            }
            for i in result.impacts
        ],
        "edits": [
            {"file": e.file_path, "rule": e.rule, "note": e.note, "manual_review": e.manual_review}
            for e in result.fixes.edits
        ],
        "unfixable": [
            {
                "file": u.file_path,
                "lines": list(u.line_range) if u.line_range else None,
                "reason": u.reason,
            }
            for u in result.fixes.unfixable
        ],
        "llm_status": result.fixes.llm_status,
        "llm_alternatives": [
            {"file": e.file_path, "note": e.note, "diff": build_patch(FixResult(edits=(e,)))}
            for e in result.fixes.llm_alternatives
        ],
        "patch": result.patch,
        "report": result.report,
    }


class RunStore:
    def __init__(self) -> None:
        self._runs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def create(self) -> str:
        run_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._runs[run_id] = {"status": "pending"}
            while len(self._runs) > MAX_RUNS:
                self._runs.popitem(last=False)
        return run_id

    def update(self, run_id: str, **fields: Any) -> None:
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id].update(fields)

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            return dict(run) if run else None


def create_app() -> FastAPI:
    app = FastAPI(title="Self-Maintaining APIs", docs_url=None, redoc_url=None)
    store = RunStore()
    pool = ThreadPoolExecutor(max_workers=2)

    def work(run_id: str, req: AnalyzeRequest, v1: str, v2: str, repo: str) -> None:
        store.update(run_id, status="running")
        try:
            result = run_pipeline(v1, v2, repo, llm=req.llm)
            store.update(
                run_id, status="done", result=serialize(result), pipeline=result, repo=repo
            )
        except SelfMaintainingError as exc:
            store.update(run_id, status="error", error=str(exc))
        except Exception:  # noqa: BLE001 - never leak internals to the page
            log.exception("analysis failed")
            store.update(
                run_id, status="error", error="Unexpected error while analysing; see server log."
            )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/defaults")
    def defaults() -> dict[str, Any]:
        root = project_root()
        demo = root / "demo"
        rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
        return {
            "spec_v1": rel(demo / "paymentsapi_v1.yaml"),
            "spec_v2": rel(demo / "paymentsapi_v2.yaml"),
            "repo_path": rel(demo / "sample_app"),
            "urls_enabled": os.environ.get("SELFMAINT_ALLOW_URLS") == "1",
            "real_pr_enabled": bool(
                os.environ.get("SELFMAINT_ALLOW_REAL_PR") == "1" and os.environ.get("GITHUB_TOKEN")
            ),
            "llm_available": bool(os.environ.get("ANTHROPIC_API_KEY"))
            or recorded_available(demo / "sample_app"),
            "llm_mode": "live"
            if os.environ.get("ANTHROPIC_API_KEY")
            else ("recorded" if recorded_available(demo / "sample_app") else None),
        }

    @app.post("/api/analyze")
    def analyze(req: AnalyzeRequest) -> dict[str, str]:
        v1 = _resolve_spec(req.spec_v1, "spec v1")
        v2 = _resolve_spec(req.spec_v2, "spec v2")
        repo = _resolve_local(req.repo_path, "repository path")
        run_id = store.create()
        pool.submit(work, run_id, req, v1, v2, repo)
        return {"run_id": run_id}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        run = store.get(run_id)
        if run is None:
            raise HTTPException(404, "unknown run id")
        return {k: v for k, v in run.items() if k in {"status", "result", "error"}}

    @app.post("/api/open-pr")
    def open_pull_request(req: OpenPRRequest) -> dict[str, Any]:
        run = store.get(req.run_id)
        if run is None or run.get("status") != "done":
            raise HTTPException(409, "run is not finished")
        result: PipelineResult = run["pipeline"]
        real = os.environ.get("SELFMAINT_ALLOW_REAL_PR") == "1"
        token = os.environ.get("GITHUB_TOKEN") if real else None
        out_dir = Path(tempfile.mkdtemp(prefix="selfmaint-"))
        pr = open_pr(
            result.patch,
            result.pr_body,
            Path(run["repo"]),
            token,
            out_dir,
            api_name=result.api_name,
        )
        return {
            "opened": pr.opened,
            "pr_url": pr.pr_url,
            "message": pr.message,
            "error": pr.error,
            "pr_body": result.pr_body,
            "real_pr": bool(token),
        }

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
