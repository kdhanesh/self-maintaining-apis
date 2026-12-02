from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from selfmaintaining.differ import loader
from selfmaintaining.differ.loader import load_spec, load_specs
from selfmaintaining.errors import (
    SpecFetchError,
    SpecFormatError,
    SpecLocationError,
    SpecVersionError,
)

DOC = {"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {}}


def test_loads_json_and_yaml(tmp_path: Path) -> None:
    j = tmp_path / "a.json"
    j.write_text(json.dumps(DOC))
    y = tmp_path / "a.yaml"
    y.write_text("openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths: {}\n")
    assert load_spec(str(j)).document["openapi"] == "3.0.3"
    assert load_spec(str(y)).document["openapi"] == "3.1.0"


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SpecLocationError) as exc:
        load_spec(str(tmp_path / "nope.yaml"))
    assert "nope.yaml" in str(exc.value)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_empty_location_identifies_which_and_skips_other(
    value, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(loader, "_read_file", lambda _loc: pytest.fail("must not load"))
    with pytest.raises(SpecLocationError) as exc:
        load_specs(value, "whatever.yaml")
    assert exc.value.which == "spec v1"
    with pytest.raises(SpecLocationError) as exc:
        load_specs("whatever.yaml", value)
    assert exc.value.which == "spec v2"


def test_invalid_content(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("openapi: [unclosed\n")
    with pytest.raises(SpecFormatError):
        load_spec(str(bad))
    scalar = tmp_path / "scalar.yaml"
    scalar.write_text("just a string\n")
    with pytest.raises(SpecFormatError):
        load_spec(str(scalar))


@pytest.mark.parametrize(
    "doc,found",
    [({"info": {}}, None), ({"openapi": "2.0"}, "2.0"), ({"openapi": "swagger"}, "swagger")],
)
def test_version_gate(doc, found, tmp_path: Path) -> None:
    p = tmp_path / "v.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(SpecVersionError) as exc:
        load_spec(str(p))
    assert exc.value.found == found


def _fake_get(status: int = 200, text: str = json.dumps(DOC), exc: Exception | None = None):
    def get(url, **_kw):
        if exc:
            raise exc
        return httpx.Response(status, text=text, request=httpx.Request("GET", url))

    return get


def test_url_success(monkeypatch) -> None:
    monkeypatch.setattr(httpx, "get", _fake_get())
    assert load_spec("https://example.com/spec.json").document["openapi"] == "3.0.3"


@pytest.mark.parametrize(
    "kwargs,needle",
    [
        ({"status": 404}, "404"),
        ({"exc": httpx.ConnectError("boom")}, "connection"),
        ({"exc": httpx.ReadTimeout("slow")}, "no response"),
    ],
)
def test_url_failures(monkeypatch, kwargs, needle) -> None:
    monkeypatch.setattr(httpx, "get", _fake_get(**kwargs))
    with pytest.raises(SpecFetchError) as exc:
        load_spec("https://example.com/spec.json")
    assert "example.com" in str(exc.value) and needle in str(exc.value)
