"""End-to-end flow on the demo fixtures (task 8.2)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from selfmaintaining.models import ChangeType
from selfmaintaining.pipeline import run_pipeline
from selfmaintaining.pr.opener import open_pr

DEMO = Path(__file__).resolve().parent.parent / "demo"


def test_full_demo_flow_under_60_seconds(tmp_path: Path) -> None:
    app = tmp_path / "sample_app"
    shutil.copytree(DEMO / "sample_app", app, ignore=shutil.ignore_patterns("__pycache__"))
    start = time.perf_counter()
    result = run_pipeline(
        str(DEMO / "paymentsapi_v1.yaml"),
        str(DEMO / "paymentsapi_v2.yaml"),
        app,
        out_dir=tmp_path / "out",
    )
    pr = open_pr(
        result.patch, result.pr_body, app, None, tmp_path / "out", api_name=result.api_name
    )
    assert time.perf_counter() - start < 60

    assert {c.change_type for c in result.changes} == set(ChangeType)
    assert [i.file_path for i in result.impacts] == ["checkout.js", "payments_client.py"]
    for expected in (
        '-    cents = payment["amount"]',
        '+    cents = int(payment["amount"])',
        '+    return {"Authorization": f"Bearer {API_KEY}"',
        "+  const total = parseInt(payment.amount, 10);",
        '+    body = {"amount": str(amount_cents)',
    ):
        assert expected in result.patch, expected
    assert "MANUAL REVIEW REQUIRED" in result.report
    assert (
        Path(pr.body_file).is_absolute()
        and "Self-Maintaining APIs" in Path(pr.body_file).read_text()
    )
