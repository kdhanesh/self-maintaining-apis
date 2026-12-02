"""Server base URL change detection and rewrite (Requirement 10, task 14)."""

from __future__ import annotations

from pathlib import Path

import pytest

from selfmaintaining.differ.base_url import diff_server_base_url, extract_server_base_url
from selfmaintaining.fixer.base_url import rewrite_base_url
from selfmaintaining.models import ChangeType, Severity
from selfmaintaining.pipeline import run_pipeline
from selfmaintaining.scanner.base_url import base_url_patterns, extract_version_segment

OLD = "https://api.example.com/v1"
NEW = "https://api.example.com/v2"


def spec(url: str) -> dict:
    return {"openapi": "3.0.0", "servers": [{"url": url}]}


def test_detects_changed_base_url_as_critical() -> None:
    (change,) = diff_server_base_url(spec(OLD), spec(NEW))
    assert change.change_type is ChangeType.SERVER_BASE_URL_CHANGED
    assert change.severity is Severity.CRITICAL
    assert (change.old_value, change.new_value) == (OLD, NEW)


@pytest.mark.parametrize("other", [OLD, OLD + "/"])
def test_no_change_when_urls_match(other: str) -> None:
    assert diff_server_base_url(spec(OLD), spec(other)) == []


@pytest.mark.parametrize("document", [{}, {"servers": []}, {"servers": "bad"}])
def test_missing_or_malformed_servers_default_to_root(document: dict) -> None:
    assert extract_server_base_url(document) == "/"


def test_version_segment_extraction() -> None:
    assert extract_version_segment(OLD) == "/v1"
    assert extract_version_segment("https://api.example.com/v2.1") == "/v2.1"
    assert extract_version_segment("https://api.example.com") is None
    assert extract_version_segment("/") is None


def test_default_root_url_is_never_searched_for() -> None:
    assert base_url_patterns("/") == []


def test_rewrites_full_url_inside_longer_string() -> None:
    new, rewritten, skipped = rewrite_base_url(f'url = "{OLD}/payments"\n', OLD, NEW)
    assert new == f'url = "{NEW}/payments"\n'
    assert rewritten == [1] and skipped == []


@pytest.mark.parametrize("lookalike", ["v10", "v1.5", "v1-beta"])
def test_does_not_rewrite_lookalike_versions(lookalike: str) -> None:
    content = f'url = "https://api.example.com/{lookalike}/thing"\n'
    assert rewrite_base_url(content, OLD, NEW) == (content, [], [])


def test_rewrites_segment_when_host_is_on_the_line() -> None:
    content = 'path = "api.example.com" + "/v1/payments"\n'
    new, rewritten, skipped = rewrite_base_url(content, OLD, NEW)
    assert '"/v2/payments"' in new and rewritten == [1] and skipped == []


def test_ambiguous_segment_is_left_alone_and_reported() -> None:
    content = 'other = "/v1/export.csv"\n'
    new, rewritten, skipped = rewrite_base_url(content, OLD, NEW)
    assert new == content and rewritten == []
    assert [(s.line, s.matched) for s in skipped] == [(1, "/v1")]


@pytest.mark.parametrize("new_url", ["/v2", "https://{region}.example.com/v2", "/"])
def test_non_literal_urls_are_not_rewritten(new_url: str) -> None:
    content = f'BASE = "{OLD}"\n'
    assert rewrite_base_url(content, OLD, new_url) == (content, [], [])


def _write_inputs(tmp_path: Path, v2_url: str) -> tuple[str, str, Path]:
    body = 'openapi: 3.0.0\ninfo: {{title: T, version: "{v}"}}\nservers: [{{url: "{u}"}}]\npaths: {{}}\n'
    (tmp_path / "v1.yaml").write_text(body.format(v=1, u=OLD), encoding="utf-8")
    (tmp_path / "v2.yaml").write_text(body.format(v=2, u=v2_url), encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "client.py").write_text(
        f'BASE = "{OLD}"\nEXPORT = "/v1/export.csv"\n', encoding="utf-8"
    )
    return str(tmp_path / "v1.yaml"), str(tmp_path / "v2.yaml"), repo


def test_pipeline_patches_and_reports_both_outcomes(tmp_path: Path) -> None:
    v1, v2, repo = _write_inputs(tmp_path, NEW)
    result = run_pipeline(v1, v2, repo)
    assert f'+BASE = "{NEW}"' in result.patch
    assert "+EXPORT" not in result.patch
    assert "on line(s) 1" in result.report
    assert "'/v1' left unchanged" in result.report and "line 2" in result.report


def test_pipeline_makes_no_edits_when_url_is_unchanged(tmp_path: Path) -> None:
    v1, v2, repo = _write_inputs(tmp_path, OLD)
    result = run_pipeline(v1, v2, repo)
    assert result.changes == () and result.patch == ""
