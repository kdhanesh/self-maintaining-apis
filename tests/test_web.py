from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from selfmaintaining.web import app as webapp

DEMO = Path(__file__).resolve().parent.parent / "demo"


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.delenv("SELFMAINT_ALLOWED_ROOTS", raising=False)
    monkeypatch.delenv("SELFMAINT_ALLOW_URLS", raising=False)
    monkeypatch.delenv("SELFMAINT_ALLOW_REAL_PR", raising=False)
    return TestClient(webapp.create_app())


def _wait(client: TestClient, run_id: str) -> dict:
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in {"done", "error"}:
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def _demo_body(**kw) -> dict:
    return {
        "spec_v1": "demo/paymentsapi_v1.yaml",
        "spec_v2": "demo/paymentsapi_v2.yaml",
        "repo_path": "demo/sample_app",
        **kw,
    }


def test_index_and_static_assets_served(client) -> None:
    page = client.get("/")
    assert page.status_code == 200 and "Self-Maintaining APIs" in page.text
    assert "https://" not in page.text.replace("https://github.com/kdhanesh", "").replace(
        "http://www.w3.org", ""
    )  # no CDN
    for asset in ("app.js", "style.css"):
        assert client.get(f"/static/{asset}").status_code == 200


def test_defaults_point_at_demo(client) -> None:
    d = client.get("/api/defaults").json()
    assert d["repo_path"] == "demo/sample_app" and d["real_pr_enabled"] is False
    assert d["llm_mode"] == "recorded"  # no key set; the demo ships recorded suggestions


def test_analyze_happy_path_and_polling(client) -> None:
    run_id = client.post("/api/analyze", json=_demo_body()).json()["run_id"]
    run = _wait(client, run_id)
    assert run["status"] == "done"
    res = run["result"]
    assert res["api_name"].startswith("PaymentsAPI")
    assert len(res["changes"]) == 10 and res["change_count"] == 18
    assert [i["file"] for i in res["impacts"]] == ["checkout.js", "payments_client.py"]
    assert res["patch"].startswith("diff --git") and res["edits"]
    assert {c["severity"] for c in res["changes"]} == {"critical", "major"}


def test_unknown_run_is_404(client) -> None:
    assert client.get("/api/runs/nope").status_code == 404


def test_pipeline_errors_surface_as_run_error(client, tmp_path, monkeypatch) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("openapi: '2.0'\n")
    monkeypatch.setenv("SELFMAINT_ALLOWED_ROOTS", f"{DEMO}:{tmp_path}")
    body = _demo_body(spec_v1=str(bad))
    run = _wait(client, client.post("/api/analyze", json=body).json()["run_id"])
    assert run["status"] == "error" and "2.0" in run["error"]


def test_empty_state_when_specs_identical(client) -> None:
    body = _demo_body(spec_v2="demo/paymentsapi_v1.yaml")
    run = _wait(client, client.post("/api/analyze", json=body).json()["run_id"])
    assert (
        run["status"] == "done" and run["result"]["changes"] == [] and run["result"]["patch"] == ""
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("repo_path", "/etc"),
        ("repo_path", "../../.."),
        ("spec_v1", "/etc/passwd"),
        ("spec_v1", "https://example.com/spec.json"),
        ("spec_v1", "  "),
    ],
)
def test_path_and_url_restrictions(client, field, value) -> None:
    res = client.post("/api/analyze", json=_demo_body(**{field: value}))
    assert res.status_code == 400


def test_open_pr_without_token_returns_body(client) -> None:
    run_id = client.post("/api/analyze", json=_demo_body()).json()["run_id"]
    _wait(client, run_id)
    r = client.post("/api/open-pr", json={"run_id": run_id}).json()
    assert r["opened"] is False and r["real_pr"] is False and r["error"] is None
    assert "Self-Maintaining APIs" in r["pr_body"]


def test_open_pr_ignores_token_unless_explicitly_allowed(client, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    run_id = client.post("/api/analyze", json=_demo_body()).json()["run_id"]
    _wait(client, run_id)
    assert client.post("/api/open-pr", json={"run_id": run_id}).json()["real_pr"] is False


def test_open_pr_failure_keeps_results_and_reports_error(client, monkeypatch, tmp_path) -> None:
    app_copy = tmp_path / "demo" / "sample_app"
    shutil.copytree(DEMO / "sample_app", app_copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("SELFMAINT_ALLOWED_ROOTS", f"{DEMO}:{tmp_path}")
    monkeypatch.setenv("SELFMAINT_ALLOW_REAL_PR", "1")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    run_id = client.post("/api/analyze", json=_demo_body(repo_path=str(app_copy))).json()["run_id"]
    _wait(client, run_id)
    r = client.post("/api/open-pr", json={"run_id": run_id}).json()  # not a git repo -> fallback
    assert r["opened"] is False and r["error"] and r["real_pr"] is True and r["pr_body"]
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"


def test_open_pr_before_run_finishes_is_conflict(client) -> None:
    assert client.post("/api/open-pr", json={"run_id": "missing"}).status_code == 409


def test_llm_toggle_returns_labelled_recorded_alternatives(client) -> None:
    run_id = client.post("/api/analyze", json=_demo_body(llm=True)).json()["run_id"]
    res = _wait(client, run_id)["result"]
    assert "no live API call" in res["llm_status"]
    (alt,) = res["llm_alternatives"]
    assert alt["file"] == "payments_client.py" and "/refunds" in alt["diff"]
    assert "Recorded suggestion" in alt["note"]
