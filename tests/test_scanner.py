from __future__ import annotations

import time
from pathlib import Path

import pytest

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.differ.loader import load_spec
from selfmaintaining.errors import RepoScanError
from selfmaintaining.models import BreakingChange, ChangeType, Severity
from selfmaintaining.scanner.patterns import path_regex
from selfmaintaining.scanner.scanner import load_repo_files, scan_repo

DEMO = Path(__file__).resolve().parent.parent / "demo"


def _field_change(name: str) -> BreakingChange:
    return BreakingChange(
        ChangeType.FIELD_REMOVED, Severity.MAJOR, "/a", "GET", field=name, location="response"
    )


def test_path_regex_matches_params_but_not_longer_paths() -> None:
    r = path_regex("/payments/{id}")
    assert r.search('f"{BASE}/payments/{payment_id}"')
    assert r.search("`${BASE}/payments/${id}`")
    assert not r.search("/payments/{id}/refund")
    assert path_regex("/payments").search('"/payments?limit=1"')
    assert not path_regex("/payments").search("/payments/{id}")


def test_filters_extensions_and_reports_line_numbers(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\nprint(d['legacy'])\ny = d['legacy']\n")
    (tmp_path / "b.txt").write_text("legacy\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "c.js").write_text("legacy\n")
    (impact,) = scan_repo(tmp_path, [_field_change("legacy")])
    assert impact.file_path == "a.py"
    assert (impact.first_line, impact.match_count) == (2, 2)
    assert [m.line for m in impact.matches] == [2, 3]


def test_word_boundaries_and_comments_ignored(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(
        "legacy_other = 1\n# legacy in a comment\nx = 'legacy'  # trailing\n"
    )
    (impact,) = scan_repo(tmp_path, [_field_change("legacy")])
    assert [m.line for m in impact.matches] == [3]


def test_zero_matches_is_success(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    assert scan_repo(tmp_path, [_field_change("nothing")]) == []


@pytest.mark.parametrize("bad", ["does-not-exist", "file"])
def test_inaccessible_repo(bad: str, tmp_path: Path) -> None:
    target = tmp_path / bad
    if bad == "file":
        target.write_text("x")
    with pytest.raises(RepoScanError):
        scan_repo(target, [])


def test_demo_impacts() -> None:
    changes = diff_specs(
        load_spec(str(DEMO / "paymentsapi_v1.yaml")), load_spec(str(DEMO / "paymentsapi_v2.yaml"))
    )
    impacts = scan_repo(DEMO / "sample_app", changes)
    assert [i.file_path for i in impacts] == ["checkout.js", "payments_client.py"]
    py = next(i for i in impacts if i.file_path.endswith(".py"))
    refund_ref = next(c.ref for c in changes if c.change_type is ChangeType.ENDPOINT_REMOVED)
    assert refund_ref in py.change_refs
    assert any("legacy_flag" in m.text for m in py.matches)
    files = load_repo_files(DEMO / "sample_app", [i.file_path for i in impacts])
    assert set(files) == {"checkout.js", "payments_client.py"}


def test_performance_smoke_1000_files(tmp_path: Path) -> None:
    for i in range(1000):
        (tmp_path / f"m{i}.py").write_text(
            "\n".join(f"v{j} = {j}" for j in range(40)) + "\nlegacy = 1\n"
        )
    start = time.perf_counter()
    impacts = scan_repo(tmp_path, [_field_change("legacy")])
    assert len(impacts) == 1000
    assert time.perf_counter() - start < 30
